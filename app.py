# app.py — Gerenciador de redes (Facebook + Instagram)
# Versão com suporte a Templates/Máscaras ("Aplique Modelo")

import os, re, html, json, time, sqlite3, uuid, datetime as dt
import requests, streamlit as st
from PIL import Image, ImageOps
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

load_dotenv()
G = f"https://graph.facebook.com/{os.getenv('GRAPH_VERSION', 'v23.0')}"
PAGE, TOKEN, IG = os.getenv("META_PAGE_ID"), os.getenv("META_PAGE_TOKEN"), os.getenv("META_IG_USER_ID")
CLOUD, PRESET = os.getenv("CLOUDINARY_CLOUD"), os.getenv("CLOUDINARY_PRESET")
REDES = ["Facebook", "Instagram"]
SALVOS = os.getenv("PASTA_SALVOS", "salvos")
ICON = {"agendado": "⏰", "publicando": "⏳", "publicado": "✅", "parcial": "⚠️", "erro": "❌"}
os.makedirs("uploads", exist_ok=True)
os.makedirs(SALVOS, exist_ok=True)

# ---------- Formatos (editáveis na aba Formatos, salvos em formatos.json) ----------
PADRAO = [
    {"rede": "Instagram", "nome": "Feed retrato 4:5", "w": 1080, "h": 1350, "limite": 2200},
    {"rede": "Instagram", "nome": "Feed quadrado", "w": 1080, "h": 1080, "limite": 2200},
    {"rede": "Instagram", "nome": "Stories / Reels 9:16", "w": 1080, "h": 1920, "limite": 2200},
    {"rede": "Facebook", "nome": "Feed retrato 4:5", "w": 1080, "h": 1350, "limite": 63206},
    {"rede": "Facebook", "nome": "Link / paisagem", "w": 1200, "h": 630, "limite": 63206},
]

def formatos():
    try:
        return json.load(open("formatos.json", encoding="utf-8"))
    except Exception:
        return PADRAO

def fmt(rede, nome):
    return next(f for f in formatos() if f["rede"] == rede and f["nome"] == nome)

# ---------- Banco de dados ----------
def q(sql, args=()):
    with sqlite3.connect("posts.db") as c:
        c.row_factory = sqlite3.Row
        return c.execute(sql, args).fetchall()

q("""create table if not exists posts(id integer primary key, legenda text, img text, template text,
     nets text, fmts text, quando text, status text default 'agendado',
     ids text default '{}', erro text default '')""")
q("""create table if not exists logs(id integer primary key, post_id integer,
     quando text, nivel text, msg text)""")

def log(post_id, nivel, msg):
    try:
        q("insert into logs(post_id, quando, nivel, msg) values(?,?,?,?)",
          (post_id, dt.datetime.now().isoformat(timespec="seconds"), nivel, msg))
    except Exception:
        pass

# ---------- Processamento de Imagem ----------
def preparar(path, w, h, template_path=None):
    """Redimensiona a imagem base e aplica o template por cima, se houver."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    # Ajusta a imagem de conteúdo para preencher o formato
    im = ImageOps.fit(im, (w, h), Image.LANCZOS)
    
    if template_path and os.path.exists(template_path):
        # Carrega o template mantendo a transparência (RGBA)
        tpl = ImageOps.exif_transpose(Image.open(template_path)).convert("RGBA")
        # Redimensiona o template para cobrir exatamente o mesmo tamanho
        tpl = ImageOps.fit(tpl, (w, h), Image.LANCZOS)
        # Cola o template por cima (0,0) usando ele mesmo como máscara (respeita transparência)
        im.alpha_composite(tpl)
        
    out = f"{path.rsplit('.', 1)[0]}_{w}x{h}_final.jpg"
    # Converte de volta para RGB para salvar como JPG
    im.convert("RGB").save(out, quality=90)
    return out

# ---------- Publicação ----------
def ok(r):
    j = r.json()
    if r.status_code >= 400:
        raise RuntimeError(j.get("error", {}).get("message", r.text))
    return j

def pub_facebook(legenda, path):
    if path:
        with open(path, "rb") as f:
            j = ok(requests.post(f"{G}/{PAGE}/photos", data={"caption": legenda, "access_token": TOKEN},
                                 files={"source": f}, timeout=90))
        return j.get("post_id") or j["id"]
    return ok(requests.post(f"{G}/{PAGE}/feed", data={"message": legenda, "access_token": TOKEN}, timeout=60))["id"]

def pub_instagram(legenda, path):
    if not path:
        raise RuntimeError("Instagram exige imagem")
    with open(path, "rb") as f:
        url = ok(requests.post(f"https://api.cloudinary.com/v1_1/{CLOUD}/image/upload",
                               data={"upload_preset": PRESET}, files={"file": f}, timeout=90))["secure_url"]
    c = ok(requests.post(f"{G}/{IG}/media", data={"image_url": url, "caption": legenda, "access_token": TOKEN}, timeout=60))
    for _ in range(20):
        time.sleep(3)
        stt = ok(requests.get(f"{G}/{c['id']}", params={"fields": "status_code", "access_token": TOKEN}, timeout=30))
        if stt.get("status_code") == "FINISHED":
            break
        if stt.get("status_code") == "ERROR":
            raise RuntimeError("Instagram rejeitou a mídia (status ERROR)")
    else:
        raise RuntimeError("Instagram não terminou de processar em 60s")
    return ok(requests.post(f"{G}/{IG}/media_publish", data={"creation_id": c["id"], "access_token": TOKEN}, timeout=60))["id"]

def publicar(pid):
    p = q("select * from posts where id=?", (pid,))[0]
    q("update posts set status='publicando' where id=?", (pid,))
    ids, erros, fm = {}, [], json.loads(p["fmts"])
    try:
        for n in json.loads(p["nets"]):
            try:
                f = fmt(n, fm[n])
                # Passa o template para a função de preparo
                path = preparar(p["img"], f["w"], f["h"], p["template"]) if p["img"] else None
                ids[n] = {"Facebook": pub_facebook, "Instagram": pub_instagram}[n](p["legenda"], path)
                log(pid, "info", f"{n} publicado: {ids[n]}")
            except Exception as e:
                erros.append(f"{n}: {e}")
                log(pid, "erro", f"{n}: {e}")
        status = "publicado" if not erros else ("parcial" if ids else "erro")
        q("update posts set status=?, ids=?, erro=? where id=?", (status, json.dumps(ids), "\n".join(erros), pid))
    except Exception as e:
        q("update posts set status='erro', erro=? where id=?", (str(e), pid))
        log(pid, "fatal", str(e))
        raise

def due():
    agora = dt.datetime.now().isoformat(timespec="minutes")
    for r in q("select id from posts where status='agendado' and quando<=?", (agora,)):
        with sqlite3.connect("posts.db") as c:
            cur = c.execute("update posts set status='publicando' where id=? and status='agendado'", (r["id"],))
            if cur.rowcount == 0:
                continue
        publicar(r["id"])

@st.cache_resource
def iniciar():
    s = BackgroundScheduler()
    s.add_job(due, "interval", seconds=30)
    s.start()
    return s

iniciar()

# ---------- Métricas ----------
def metricas(p):
    ids, m = json.loads(p["ids"]), {}
    if not ids:
        return {"aviso": "sem métricas ainda (publicação não concluída)"}
    try:
        if "Facebook" in ids:
            j = ok(requests.get(f"{G}/{ids['Facebook']}", timeout=30, params={
                "fields": "reactions.summary(true),comments.summary(true),shares", "access_token": TOKEN}))
            m["Facebook"] = (j["reactions"]["summary"]["total_count"], j["comments"]["summary"]["total_count"],
                             j.get("shares", {}).get("count", 0))
        if "Instagram" in ids:
            j = ok(requests.get(f"{G}/{ids['Instagram']}", timeout=30, params={
                "fields": "like_count,comments_count", "access_token": TOKEN}))
            m["Instagram"] = (j.get("like_count", 0), j.get("comments_count", 0), None)
    except Exception as e:
        m["erro"] = str(e)
    return m

# ---------- Interface ----------
st.set_page_config("Gerenciador de redes", "📣", layout="wide")
st.title("📣 Gerenciador de redes")
if not (TOKEN and PAGE):
    st.warning("Preencha o arquivo .env (veja o README) para publicar de verdade.")
t1, t2, t3, t4 = st.tabs(["Criar", "Fila", "Ao vivo", "Formatos"])

def nome_seguro(s):
    return re.sub(r'[\\/:*?"<>|]+', "", s).strip().strip(".") or "sem-titulo"

def mockup(rede, base, template_img, f, cap, conta="sua_conta"):
    texto = html.escape(cap) or "<span style='opacity:.5'>A legenda aparece aqui…</span>"
    
    def foto():
        if base:
            # Simula a mesclagem para o preview em miniatura
            w_prev, h_prev = f["w"] // 3, f["h"] // 3
            img_prev = ImageOps.fit(base, (w_prev, h_prev), Image.LANCZOS).convert("RGBA")
            if template_img:
                tpl_prev = ImageOps.fit(template_img, (w_prev, h_prev), Image.LANCZOS).convert("RGBA")
                img_prev.alpha_composite(tpl_prev)
            st.image(img_prev.convert("RGB"))
        else:
            st.info("Sem imagem")
            
    with st.container(border=True):
        if rede == "Instagram":
            st.markdown(f"**👤 {conta}**")
            foto()
            st.markdown("❤️  💬  ✈️")
            st.markdown(f"<div style='white-space:pre-wrap'><b>{conta}</b> {texto}</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"**👤 {conta}**  \n<span style='opacity:.6;font-size:12px'>Agora · 🌎</span>", unsafe_allow_html=True)
            foto()
            st.markdown(f"<div style='white-space:pre-wrap'>{texto}</div>", unsafe_allow_html=True)
            st.markdown("👍 Curtir  ·  💬 Comentar  ·  ↗ Compartilhar")
    st.caption(f"Formato: {f['nome']} · {f['w']}×{f['h']} px")

with t1:
    esq, dire = st.columns(2, gap="large")
    d = dt.date.today()
    h = (dt.datetime.now() + dt.timedelta(hours=1)).time().replace(second=0, microsecond=0)
    
    with esq:
        titulo = st.text_input("Título do post", help="Usado como nome da pasta ao salvar offline.")
        nets = st.multiselect("Redes", REDES, default=["Instagram"])
        
        up = st.file_uploader("Imagem de Conteúdo (Fundo)", type=["jpg", "jpeg", "png", "webp"])
        
        # --- NOVA FUNCIONALIDADE: Aplique Modelo ---
        aplicar_template = st.toggle("🎨 Aplique Modelo (Máscara/Template)")
        up_template = None
        if aplicar_template:
            up_template = st.file_uploader("Envie o Template (PNG com transparência)", type=["png", "webp"], 
                                           help="O template ficará na frente da imagem de conteúdo.")
        # -------------------------------------------
        
        fm = {n: st.selectbox(f"Formato · {n}", [f["nome"] for f in formatos() if f["rede"] == n], key="f" + n) for n in nets}
        cap = st.text_area("Legenda", height=160)
        for n in nets:
            lim = fmt(n, fm[n])["limite"]
            (st.error if len(cap) > lim else st.caption)(f"{n}: {len(cap)}/{lim}")
            
        prog = st.toggle("Programar horário de publicação")
        if prog:
            d = st.date_input("Data", d)
            h = st.time_input("Hora", h)
            
        b1, b2, b3 = st.columns(3)
        agendar = b1.button("Agendar", type="primary", disabled=not prog, use_container_width=True)
        enviar = b2.button("Enviar", use_container_width=True)
        salvar = b3.button("Salvar post", use_container_width=True)

    # Processa as imagens para a memória (para o preview)
    base = ImageOps.exif_transpose(Image.open(up)).convert("RGBA") if up else None
    template_img = ImageOps.exif_transpose(Image.open(up_template)).convert("RGBA") if up_template else None

    with dire:
        st.markdown("##### Pré-visualização")
        if base:
            st.caption(f"Imagem original: {base.width}×{base.height} px")
        for aba, rede in zip(st.tabs(["Instagram", "Facebook"]), ["Instagram", "Facebook"]):
            with aba:
                f = fmt(rede, fm[rede]) if rede in fm else next((x for x in formatos() if x["rede"] == rede), None)
                if f is None:
                    st.info("Cadastre um formato para esta rede na aba Formatos.")
                    continue
                if rede not in nets:
                    st.caption("Rede não selecionada: apenas visualização.")
                mockup(rede, base, template_img, f, cap)

    def validar(exigir_titulo=False):
        if exigir_titulo and not titulo.strip():
            return "Informe o título do post."
        if not nets:
            return "Escolha ao menos uma rede."
        if not (up or cap.strip()):
            return "Adicione imagem ou legenda."
        if any(len(cap) > fmt(n, fm[n])["limite"] for n in nets):
            return "Legenda acima do limite."
        if "Instagram" in nets and not up:
            return "O Instagram exige uma imagem."

    def criar_post(quando, status):
        path, tpl_path = "", ""
        if up:
            path = f"uploads/{uuid.uuid4().hex}_{nome_seguro(up.name)}"
            open(path, "wb").write(up.getvalue())
        if up_template:
            tpl_path = f"uploads/{uuid.uuid4().hex}_tpl_{nome_seguro(up_template.name)}"
            open(tpl_path, "wb").write(up_template.getvalue())
            
        q("insert into posts(legenda, img, template, nets, fmts, quando, status) values(?,?,?,?,?,?,?)",
          (cap, path, tpl_path, json.dumps(nets), json.dumps(fm), quando.isoformat(timespec="minutes"), status))
        return q("select max(id) as i from posts")[0]["i"]

    if agendar:
        erro = validar()
        if erro:
            st.error(erro)
        else:
            criar_post(dt.datetime.combine(d, h), "agendado")
            st.success("Agendado! Acompanhe na aba Fila.")

    if enviar:
        erro = validar()
        if erro:
            st.error(erro)
        else:
            pid = criar_post(dt.datetime.now(), "publicando")
            with st.spinner("Publicando…"):
                publicar(pid)
            r = q("select status, erro from posts where id=?", (pid,))[0]
            if r["status"] == "publicado":
                st.success("Publicado!")
            else:
                st.error(r["erro"] or "Falha ao publicar.")

    if salvar:
        erro = validar(True)
        if erro:
            st.error(erro)
        else:
            pastas = []
            for n in nets:
                f = fmt(n, fm[n])
                pasta = os.path.join(SALVOS, n, d.isoformat(), nome_seguro(titulo))
                os.makedirs(pasta, exist_ok=True)
                if base:
                    # Salva offline também com o template aplicado
                    img_final = ImageOps.fit(base, (f["w"], f["h"]), Image.LANCZOS).convert("RGBA")
                    if template_img:
                        tpl_final = ImageOps.fit(template_img, (f["w"], f["h"]), Image.LANCZOS).convert("RGBA")
                        img_final.alpha_composite(tpl_final)
                    img_final.convert("RGB").save(os.path.join(pasta, "imagem.jpg"), quality=92)
                open(os.path.join(pasta, "legenda.txt"), "w", encoding="utf-8").write(cap)
                pastas.append(os.path.abspath(pasta))
            st.success("Post salvo em:\n\n" + "\n\n".join(f"`{p}`" for p in pastas))

with t2:
    for p in q("select * from posts order by quando"):
        i = p["id"]
        with st.expander(f"{ICON[p['status']]} {p['quando'].replace('T', ' ')} · {', '.join(json.loads(p['nets']))}"):
            if p["img"]:
                st.image(p["img"], width=160)
            if p["status"] == "agendado":
                nc = st.text_area("Legenda", p["legenda"], key=f"c{i}")
                nd = st.text_input("Data/hora (AAAA-MM-DDTHH:MM)", p["quando"], key=f"d{i}")
                a, b, c = st.columns(3)
                if a.button("Salvar", key=f"s{i}"):
                    q("update posts set legenda=?, quando=? where id=?", (nc, nd, i)); st.rerun()
                if b.button("Publicar agora", key=f"p{i}"):
                    publicar(i); st.rerun()
                if c.button("Excluir", key=f"x{i}"):
                    q("delete from posts where id=?", (i,)); st.rerun()
            else:
                st.write(p["legenda"])
                if p["erro"]:
                    st.error(p["erro"])
                if st.button("Excluir", key=f"x{i}"):
                    q("delete from posts where id=?", (i,)); st.rerun()

@st.fragment(run_every=30)
def ao_vivo():
    posts = q("select * from posts where status in ('publicado','parcial') order by quando desc")
    if not posts:
        st.info("As métricas aparecem aqui depois da primeira publicação.")
    for p in posts:
        st.markdown(f"**{p['legenda'][:60] or '(sem legenda)'}**")
        for rede, v in metricas(p).items():
            if rede == "erro":
                st.caption(f"Não foi possível ler métricas: {v}")
            elif rede == "aviso":
                st.caption(v)
            else:
                st.caption(f"{rede}: ❤ {v[0]} · 💬 {v[1]}" + (f" · ↗ {v[2]}" if v[2] is not None else ""))

with t3:
    st.caption("Atualiza sozinho a cada 30 segundos.")
    ao_vivo()

with t4:
    st.caption("Confira as medidas nas páginas oficiais de cada rede e ajuste aqui quando mudarem.")
    novo = st.data_editor(formatos(), num_rows="dynamic", use_container_width=True)
    if st.button("Salvar formatos"):
        registros = novo.to_dict("records") if hasattr(novo, "to_dict") else list(novo)
        for r in registros:
            if not all(k in r for k in ("rede", "nome", "w", "h", "limite")):
                st.error(f"Formato inválido: {r}")
                st.stop()
        json.dump(registros, open("formatos.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        st.success("Salvo.")