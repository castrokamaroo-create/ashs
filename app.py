# app.py — Gerenciador de redes (Facebook + Instagram)
# Versão com Pré-visualização Fixa na Rolagem (Corrigida)

import os, re, html, json, time, sqlite3, uuid, datetime as dt
import requests, streamlit as st
from PIL import Image, ImageOps, ImageDraw, ImageFont
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
import io
import zipfile

load_dotenv()
G = f"https://graph.facebook.com/{os.getenv('GRAPH_VERSION', 'v23.0')}"
PAGE, TOKEN, IG = os.getenv("META_PAGE_ID"), os.getenv("META_PAGE_TOKEN"), os.getenv("META_IG_USER_ID")
CLOUD, PRESET = os.getenv("CLOUDINARY_CLOUD"), os.getenv("CLOUDINARY_PRESET")
REDES = ["Facebook", "Instagram"]
SALVOS = os.getenv("PASTA_SALVOS", "salvos")
ICON = {"agendado": "⏰", "publicando": "⏳", "publicado": "✅", "parcial": "⚠️", "erro": "❌"}
os.makedirs("uploads", exist_ok=True)
os.makedirs(SALVOS, exist_ok=True)

# ---------- Cache de Fontes ----------
@st.cache_resource
def baixar_fontes():
    fontes = {
        "Roboto": "https://raw.githubusercontent.com/google/fonts/main/ofl/roboto/Roboto%5Bwdth,wght%5D.ttf",
        "Oswald": "https://raw.githubusercontent.com/google/fonts/main/ofl/oswald/Oswald%5Bwght%5D.ttf",
        "Lato": "https://raw.githubusercontent.com/google/fonts/main/ofl/lato/Lato-Regular.ttf",
        "Montserrat": "https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf",
        "Open Sans": "https://raw.githubusercontent.com/google/fonts/main/ofl/opensans/OpenSans%5Bwdth,wght%5D.ttf",
    }
    caminhos = {}
    for nome, url in fontes.items():
        try:
            resp = requests.get(url, timeout=10)
            if resp.status_code == 200 and len(resp.content) > 1000:
                path = f"uploads/font_{nome.replace(' ', '_')}.ttf"
                with open(path, "wb") as f:
                    f.write(resp.content)
                caminhos[nome] = path
        except Exception:
            pass
    return caminhos

fontes_baixadas = baixar_fontes()
OPCOES_FONTES = ["arial", "courier", "times"] + list(fontes_baixadas.keys())

# ---------- Formatos ----------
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

q("""drop table if exists posts""") 
q("""create table if not exists posts(
    id integer primary key, legenda text, img text, template text,
    tpl_pos_x integer default 0, tpl_pos_y integer default 0, tpl_zoom integer default 100,
    titulo_json text default '{}', corpo_json text default '{}',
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

# ---------- Processamento de Texto ----------
def desenhar_texto(canvas, config_prefix, config):
    txt = config.get(f"{config_prefix}_txt", "")
    if not txt: return

    draw = ImageDraw.Draw(canvas)
    w, h = canvas.size
    
    font_name = config.get(f"{config_prefix}_fonte", "arial")
    font_size = int(config.get(f"{config_prefix}_size", 50))
    font_path = fontes_baixadas.get(font_name)
    if not font_path:
        if font_name == "arial": font_path = "arial.ttf"
        elif font_name == "courier": font_path = "cour.ttf"
        elif font_name == "times": font_path = "times.ttf"
    
    try:
        font = ImageFont.truetype(font_path, font_size) if font_path and os.path.exists(font_path) else ImageFont.load_default(size=font_size)
    except:
        font = ImageFont.load_default(size=font_size)

    linhas = txt.split('\n')
    bbox_linha = draw.textbbox((0, 0), "A", font=font)
    altura_linha = bbox_linha[3] - bbox_linha[1]
    espacamento = int(altura_linha * 1.2)
    
    align = config.get(f"{config_prefix}_align", "center")
    pos_x_offset = config.get(f"{config_prefix}_pos_x", 0)
    ty_base = int(h * (config.get(f"{config_prefix}_pos_y", 50) / 100.0))
    
    cor = config.get(f"{config_prefix}_cor", "#FFFFFF")
    is_bold = config.get(f"{config_prefix}_bold", 0)
    is_italic = config.get(f"{config_prefix}_italic", 0)
    is_underline = config.get(f"{config_prefix}_underline", 0)
    
    s_cor = None
    if config.get(f"{config_prefix}_sombra", 1):
        s_cor_hex = config.get(f"{config_prefix}_sombra_cor", "#000000")
        s_alfa = config.get(f"{config_prefix}_sombra_alfa", 255)
        s_rgb = tuple(int(s_cor_hex.lstrip('#')[i:i+2], 16) for i in (0, 2, 4))
        s_cor = s_rgb + (s_alfa,)

    for i, linha in enumerate(linhas):
        if not linha: continue
        
        if is_italic:
            bbox_line = draw.textbbox((0, 0), linha, font=font)
            tw = bbox_line[2] - bbox_line[0]
            th = bbox_line[3] - bbox_line[1]
            temp_img = Image.new("RGBA", (tw + 20, th + 20), (0,0,0,0))
            temp_draw = ImageDraw.Draw(temp_img)
            
            if s_cor: temp_draw.text((10, 10), linha, font=font, fill=s_cor, stroke_width=1 if is_bold else 0)
            temp_draw.text((10, 10), linha, font=font, fill=cor, stroke_width=1 if is_bold else 0)
            if is_underline: temp_draw.line([(10, 10 + font_size), (10 + tw, 10 + font_size)], fill=cor, width=2)
            
            temp_img = temp_img.transform((temp_img.width, temp_img.height), Image.AFFINE, (1, 0.2, 0, 0, 1, 0), resample=Image.BICUBIC)
            
            if align == "left": tx = (w // 2) - (tw // 2) + pos_x_offset - (tw // 2)
            elif align == "right": tx = (w // 2) - (tw // 2) + pos_x_offset + (tw // 2)
            else: tx = (w // 2) - (tw // 2) + pos_x_offset
            
            ty = ty_base + (i * espacamento)
            canvas.alpha_composite(temp_img, (tx - 10, ty - 10))
            
        else:
            bbox = draw.textbbox((0, 0), linha, font=font)
            tw = bbox[2] - bbox[0]
            
            if align == "left": tx = (w // 2) - (tw // 2) + pos_x_offset - (tw // 2)
            elif align == "right": tx = (w // 2) - (tw // 2) + pos_x_offset + (tw // 2)
            else: tx = (w // 2) - (tw // 2) + pos_x_offset
                
            ty = ty_base + (i * espacamento)
            
            if s_cor: draw.text((tx+2, ty+2), linha, font=font, fill=s_cor, stroke_width=1 if is_bold else 0)
            draw.text((tx, ty), linha, font=font, fill=cor, stroke_width=1 if is_bold else 0)
            if is_underline: draw.line([(tx, ty + font_size), (tx + tw, ty + font_size)], fill=cor, width=2)

# ---------- Processamento de Imagem ----------
def criar_arte(base_path, template_path, f, config):
    w, h = f["w"], f["h"]
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    
    if base_path and os.path.exists(base_path):
        im = ImageOps.exif_transpose(Image.open(base_path)).convert("RGBA")
        zoom = config.get("zoom", 100) / 100.0
        nw, nh = int(w * zoom), int(h * zoom)
        im = ImageOps.fit(im, (nw, nh), Image.LANCZOS)
        offset_x = int((w - nw) / 2) + config.get("pos_x", 0)
        offset_y = int((h - nh) / 2) + config.get("pos_y", 0)
        canvas.alpha_composite(im, (offset_x, offset_y))

    if template_path and os.path.exists(template_path):
        tpl = ImageOps.exif_transpose(Image.open(template_path)).convert("RGBA")
        tpl = ImageOps.fit(tpl, (w, h), Image.LANCZOS)
        canvas.alpha_composite(tpl)

    desenhar_texto(canvas, "titulo", config)
    desenhar_texto(canvas, "corpo", config)

    out = f"uploads/arte_final_{uuid.uuid4().hex}.jpg"
    canvas.convert("RGB").save(out, quality=92)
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
    if not path: raise RuntimeError("Instagram exige imagem")
    with open(path, "rb") as f:
        url = ok(requests.post(f"https://api.cloudinary.com/v1_1/{CLOUD}/image/upload",
                               data={"upload_preset": PRESET}, files={"file": f}, timeout=90))["secure_url"]
    c = ok(requests.post(f"{G}/{IG}/media", data={"image_url": url, "caption": legenda, "access_token": TOKEN}, timeout=60))
    for _ in range(20):
        time.sleep(3)
        stt = ok(requests.get(f"{G}/{c['id']}", params={"fields": "status_code", "access_token": TOKEN}, timeout=30))
        if stt.get("status_code") == "FINISHED": break
        if stt.get("status_code") == "ERROR": raise RuntimeError("Instagram rejeitou a mídia")
    return ok(requests.post(f"{G}/{IG}/media_publish", data={"creation_id": c["id"], "access_token": TOKEN}, timeout=60))["id"]

def publicar(pid):
    p = q("select * from posts where id=?", (pid,))[0]
    q("update posts set status='publicando' where id=?", (pid,))
    ids, erros, fm = {}, [], json.loads(p["fmts"])
    
    layout_config = {
        "pos_x": p["tpl_pos_x"], "pos_y": p["tpl_pos_y"], "zoom": p["tpl_zoom"],
    }
    layout_config.update(json.loads(p["titulo_json"]))
    layout_config.update(json.loads(p["corpo_json"]))
    
    try:
        for n in json.loads(p["nets"]):
            try:
                f = fmt(n, fm[n])
                path = criar_arte(p["img"], p["template"], f, layout_config) if p["img"] or p["template"] else None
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
            if cur.rowcount == 0: continue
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
    if not ids: return {"aviso": "sem métricas ainda"}
    try:
        if "Facebook" in ids:
            j = ok(requests.get(f"{G}/{ids['Facebook']}", timeout=30, params={
                "fields": "reactions.summary(true),comments.summary(true),shares", "access_token": TOKEN}))
            m["Facebook"] = (j["reactions"]["summary"]["total_count"], j["comments"]["summary"]["total_count"], j.get("shares", {}).get("count", 0))
        if "Instagram" in ids:
            j = ok(requests.get(f"{G}/{ids['Instagram']}", timeout=30, params={
                "fields": "like_count,comments_count", "access_token": TOKEN}))
            m["Instagram"] = (j.get("like_count", 0), j.get("comments_count", 0), None)
    except Exception as e:
        m["erro"] = str(e)
    return m

# ---------- Interface ----------
st.set_page_config("Gerenciador de redes", "☕", layout="wide")
st.markdown("<h1 style='display:flex; align-items:center; gap:10px;'><img src='https://em-content.zobj.net/source/apple/391/hot-beverage_2615.png' width='40'> Gerenciador de redes</h1>", unsafe_allow_html=True)
st.info("🫯 Em desenvolvimento...")

t1, t2, t3, t4 = st.tabs(["🫆 Criar", "🔔 Fila", "✨ Ao vivo", "📍 Formatos"])

def nome_seguro(s):
    return re.sub(r'[\\/:*?"<>|]+', "", s).strip().strip(".") or "sem-titulo"

def mockup(rede, base, template_img, f, cap, config, conta="sua_conta"):
    texto = html.escape(cap) or "<span style='opacity:.5'>A legenda aparece aqui…</span>"
    def foto():
        if base or template_img:
            w_prev, h_prev = f["w"] // 3, f["h"] // 3
            f_prev = {"w": w_prev, "h": h_prev}
            base_path = "uploads/temp_base.png"
            tpl_path = "uploads/temp_tpl.png"
            if base: base.save(base_path)
            if template_img: template_img.save(tpl_path)
            preview_arte = criar_arte(base_path if base else None, tpl_path if template_img else None, f_prev, config)
            st.image(preview_arte)
            for p in [base_path, tpl_path, preview_arte]:
                if os.path.exists(p): os.remove(p)
        else: st.info("Sem imagem")
            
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
    # CSS ATUALIZADO: Garante o sticky e permite rolagem interna se a tela for pequena
    st.markdown("""
        <style>
            div[data-testid="column"]:nth-of-type(2) {
                position: -webkit-sticky !important;
                position: sticky !important;
                top: 2rem !important; 
                align-self: flex-start !important;
                z-index: 99 !important;
                /* Caso o preview seja maior que a tela, permite rolar dentro dele mesmo */
                max-height: calc(100vh - 4rem) !important;
                overflow-y: auto !important; 
            }
            /* Esconde a barra de rolagem feia do preview */
            div[data-testid="column"]:nth-of-type(2)::-webkit-scrollbar {
                display: none;
            }
        </style>
    """, unsafe_allow_html=True)

    esq, dire = st.columns(2, gap="large")
    d = dt.date.today()
    h = (dt.datetime.now() + dt.timedelta(hours=1)).time().replace(second=0, microsecond=0)
    
    config_layout = {
        "pos_x": 0, "pos_y": 0, "zoom": 100,
        "titulo_txt": "", "titulo_fonte": "arial", "titulo_cor": "#FFFFFF", "titulo_size": 80, "titulo_pos_x": 0, "titulo_pos_y": 30, "titulo_bold": 1, "titulo_italic": 0, "titulo_underline": 0, "titulo_align": "center", "titulo_sombra": 1, "titulo_sombra_cor": "#000000", "titulo_sombra_alfa": 255,
        "corpo_txt": "", "corpo_fonte": "arial", "corpo_cor": "#FFFFFF", "corpo_size": 50, "corpo_pos_x": 0, "corpo_pos_y": 60, "corpo_bold": 0, "corpo_italic": 0, "corpo_underline": 0, "corpo_align": "center", "corpo_sombra": 1, "corpo_sombra_cor": "#000000", "corpo_sombra_alfa": 255,
    }
    
    with esq:
        titulo = st.text_input("Título do post", help="Usado como nome do arquivo ZIP.")
        nets = st.multiselect("Redes", REDES, default=["Instagram"])
        up = st.file_uploader("Imagem de Conteúdo (Fundo)", type=["jpg", "jpeg", "png", "webp"])
        
        aplicar_template = st.toggle("🎨 Aplique Modelo (Máscara/Template)")
        up_template = None
        
        if aplicar_template:
            up_template = st.file_uploader("Envie o Template (PNG com transparência)", type=["png", "webp"])
            
            st.markdown("**Ajuste a Imagem de Fundo (Livre):**")
            config_layout["pos_x"] = st.number_input("Posição X", value=config_layout.get("pos_x", 0), step=10)
            config_layout["pos_y"] = st.number_input("Posição Y", value=config_layout.get("pos_y", 0), step=10)
            config_layout["zoom"] = st.slider("Zoom", 10, 1000, config_layout.get("zoom", 100), step=10)
            
            st.markdown("---")
            st.markdown("### 📝 Texto na Imagem")
            
            # --- TÍTULO ---
            st.markdown("**Título**")
            config_layout["titulo_txt"] = st.text_area("Título (Enter para quebrar)", value=config_layout.get("titulo_txt", ""), height=70)
            
            # Os controles aparecem SEMPRE (não depende de ter texto)
            c1, c2, c3 = st.columns(3)
            config_layout["titulo_fonte"] = c1.selectbox("Fonte", OPCOES_FONTES, index=OPCOES_FONTES.index(config_layout.get("titulo_fonte", "arial")), key="tf")
            config_layout["titulo_size"] = c2.number_input("Tamanho (px)", value=config_layout.get("titulo_size", 80), step=5, key="ts")
            config_layout["titulo_align"] = c3.selectbox("Alinhamento", ["center", "left", "right"], index=["center", "left", "right"].index(config_layout.get("titulo_align", "center")), format_func=lambda x: {"center":"Centro", "left":"Esquerda", "right":"Direita"}[x], key="ta")
            
            c4, c5 = st.columns(2)
            config_layout["titulo_pos_x"] = c4.number_input("Posição X", value=config_layout.get("titulo_pos_x", 0), step=10, key="tpx")
            config_layout["titulo_pos_y"] = c5.slider("Posição Y (%)", 0, 100, config_layout.get("titulo_pos_y", 30), key="tpy")
            
            ct1, ct2, ct3, ct4 = st.columns(4)
            config_layout["titulo_bold"] = ct1.checkbox("Negrito", value=bool(config_layout.get("titulo_bold", 1)), key="tb")
            config_layout["titulo_italic"] = ct2.checkbox("Itálico", value=bool(config_layout.get("titulo_italic", 0)), key="ti")
            config_layout["titulo_underline"] = ct3.checkbox("Sublinhado", value=bool(config_layout.get("titulo_underline", 0)), key="tu")
            config_layout["titulo_cor"] = ct4.color_picker("Cor", config_layout.get("titulo_cor", "#FFFFFF"), key="tc")
            
            config_layout["titulo_sombra"] = st.checkbox("Sombra no Título", value=bool(config_layout.get("titulo_sombra", 1)), key="tsom")
            if config_layout["titulo_sombra"]:
                cts1, cts2 = st.columns(2)
                config_layout["titulo_sombra_cor"] = cts1.color_picker("Cor Sombra", config_layout.get("titulo_sombra_cor", "#000000"), key="tsc")
                config_layout["titulo_sombra_alfa"] = cts2.slider("Intensidade", 0, 255, config_layout.get("titulo_sombra_alfa", 255), key="tsa")

            # --- CORPO ---
            st.markdown("**Corpo do Texto**")
            config_layout["corpo_txt"] = st.text_area("Corpo (Enter para quebrar)", value=config_layout.get("corpo_txt", ""), height=100)
            
            c6, c7, c8 = st.columns(3)
            config_layout["corpo_fonte"] = c6.selectbox("Fonte", OPCOES_FONTES, index=OPCOES_FONTES.index(config_layout.get("corpo_fonte", "arial")), key="cf")
            config_layout["corpo_size"] = c7.number_input("Tamanho (px)", value=config_layout.get("corpo_size", 50), step=5, key="cs")
            config_layout["corpo_align"] = c8.selectbox("Alinhamento", ["center", "left", "right"], index=["center", "left", "right"].index(config_layout.get("corpo_align", "center")), format_func=lambda x: {"center":"Centro", "left":"Esquerda", "right":"Direita"}[x], key="ca")
            
            c9, c10 = st.columns(2)
            config_layout["corpo_pos_x"] = c9.number_input("Posição X", value=config_layout.get("corpo_pos_x", 0), step=10, key="cpx")
            config_layout["corpo_pos_y"] = c10.slider("Posição Y (%)", 0, 100, config_layout.get("corpo_pos_y", 60), key="cpy")
            
            cc1, cc2, cc3, cc4 = st.columns(4)
            config_layout["corpo_bold"] = cc1.checkbox("Negrito", value=bool(config_layout.get("corpo_bold", 0)), key="cb")
            config_layout["corpo_italic"] = cc2.checkbox("Itálico", value=bool(config_layout.get("corpo_italic", 0)), key="ci")
            config_layout["corpo_underline"] = cc3.checkbox("Sublinhado", value=bool(config_layout.get("corpo_underline", 0)), key="cu")
            config_layout["corpo_cor"] = cc4.color_picker("Cor", config_layout.get("corpo_cor", "#FFFFFF"), key="cc")
            
            config_layout["corpo_sombra"] = st.checkbox("Sombra no Corpo", value=bool(config_layout.get("corpo_sombra", 1)), key="csom")
            if config_layout["corpo_sombra"]:
                ccs1, ccs2 = st.columns(2)
                config_layout["corpo_sombra_cor"] = ccs1.color_picker("Cor Sombra", config_layout.get("corpo_sombra_cor", "#000000"), key="csc")
                config_layout["corpo_sombra_alfa"] = ccs2.slider("Intensidade", 0, 255, config_layout.get("corpo_sombra_alfa", 255), key="csa")

        fm = {n: st.selectbox(f"Formato · {n}", [f["nome"] for f in formatos() if f["rede"] == n], key="f" + n) for n in nets}
        cap = st.text_area("Legenda (texto do post)", height=160)
        for n in nets:
            lim = fmt(n, fm[n])["limite"]
            (st.error if len(cap) > lim else st.caption)(f"{n}: {len(cap)}/{lim}")
            
        prog = st.toggle("Programar horário de publicação")
        if prog:
            d = st.date_input("Data", d)
            h = st.time_input("Hora", h)
            
        b1, b2, b3 = st.columns(3)
        agendar = b1.button("⭐ Agendar", type="primary", disabled=not prog, use_container_width=True)
        enviar = b2.button("📣 Enviar", use_container_width=True)
        salvar = b3.button("💽 Salvar post", use_container_width=True)

    base = ImageOps.exif_transpose(Image.open(up)).convert("RGBA") if up else None
    template_img = ImageOps.exif_transpose(Image.open(up_template)).convert("RGBA") if up_template else None

    with dire:
        st.markdown("##### Pré-visualização")
        for aba, rede in zip(st.tabs(["Instagram", "Facebook"]), ["Instagram", "Facebook"]):
            with aba:
                f = fmt(rede, fm[rede]) if rede in fm else next((x for x in formatos() if x["rede"] == rede), None)
                if f is None:
                    st.info("Cadastre um formato para esta rede na aba Formatos.")
                    continue
                if rede not in nets: st.caption("Rede não selecionada: apenas visualização.")
                mockup(rede, base, template_img, f, cap, config_layout)

    def validar(exigir_titulo=False):
        if exigir_titulo and not titulo.strip(): return "Informe o título do post."
        if not nets: return "Escolha ao menos uma rede."
        if not (up or cap.strip()): return "Adicione imagem ou legenda."
        if any(len(cap) > fmt(n, fm[n])["limite"] for n in nets): return "Legenda acima do limite."
        if "Instagram" in nets and not up: return "O Instagram exige uma imagem."

    def criar_post(quando, status):
        path, tpl_path = "", ""
        if up:
            path = f"uploads/{uuid.uuid4().hex}_{nome_seguro(up.name)}"
            open(path, "wb").write(up.getvalue())
        if up_template:
            tpl_path = f"uploads/{uuid.uuid4().hex}_tpl_{nome_seguro(up_template.name)}"
            open(tpl_path, "wb").write(up_template.getvalue())
            
        titulo_config = {k.replace("titulo_", ""): v for k, v in config_layout.items() if k.startswith("titulo_")}
        corpo_config = {k.replace("corpo_", ""): v for k, v in config_layout.items() if k.startswith("corpo_")}
        
        q("""insert into posts(legenda, img, template, tpl_pos_x, tpl_pos_y, tpl_zoom, titulo_json, corpo_json, nets, fmts, quando, status) 
             values(?,?,?,?,?,?,?,?,?,?,?,?)""",
          (cap, path, tpl_path, 
           config_layout.get("pos_x", 0), config_layout.get("pos_y", 0), config_layout.get("zoom", 100),
           json.dumps(titulo_config), json.dumps(corpo_config),
           json.dumps(nets), json.dumps(fm), quando.isoformat(timespec="minutes"), status))
        return q("select max(id) as i from posts")[0]["i"]

    if agendar:
        erro = validar()
        if erro: st.error(erro)
        else:
            criar_post(dt.datetime.combine(d, h), "agendado")
            st.success("Agendado! Acompanhe na aba Fila.")

    if enviar:
        erro = validar()
        if erro: st.error(erro)
        else:
            pid = criar_post(dt.datetime.now(), "publicando")
            with st.spinner("Publicando…"):
                publicar(pid)
            r = q("select status, erro from posts where id=?", (pid,))[0]
            if r["status"] == "publicado": st.success("Publicado!")
            else: st.error(r["erro"] or "Falha ao publicar.")

    if salvar:
        erro = validar(True)
        if erro: 
            st.error(erro)
        else:
            if up:
                rede_ref = nets[0]
                f_ref = fmt(rede_ref, fm[rede_ref])
                
                base_path_zip = "uploads/temp_base_zip.png"
                tpl_path_zip = "uploads/temp_tpl_zip.png"
                base.save(base_path_zip)
                if template_img: template_img.save(tpl_path_zip)
                
                img_path = criar_arte(base_path_zip, tpl_path_zip if template_img else None, f_ref, config_layout)
                
                with open(img_path, "rb") as f:
                    img_bytes = f.read()
                
                for p in [base_path_zip, tpl_path_zip, img_path]:
                    if os.path.exists(p): os.remove(p)
            else:
                img_bytes = None

            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                if img_bytes:
                    zip_file.writestr("imagem.jpg", img_bytes)
                zip_file.writestr("legenda.txt", cap)
            
            st.success("Arquivo ZIP pronto para download!")
            st.download_button(
                label="📥 Baixar ZIP (Imagem + Legenda)",
                data=zip_buffer.getvalue(),
                file_name=f"{nome_seguro(titulo)}.zip",
                mime="application/zip",
                use_container_width=True
            )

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
                    q("delete posts where id=?", (i,)); st.rerun()
            else:
                st.write(p["legenda"])
                if p["erro"]: st.error(p["erro"])
                if st.button("Excluir", key=f"x{i}"):
                    q("delete posts where id=?", (i,)); st.rerun()

@st.fragment(run_every=30)
def ao_vivo():
    posts = q("select * from posts where status in ('publicado','parcial') order by quando desc")
    if not posts: st.info("As métricas aparecem aqui depois da primeira publicação.")
    for p in posts:
        st.markdown(f"**{p['legenda'][:60] or '(sem legenda)'}**")
        for rede, v in metricas(p).items():
            if rede == "erro": st.caption(f"Não foi possível ler métricas: {v}")
            elif rede == "aviso": st.caption(v)
            else: st.caption(f"{rede}: ❤ {v[0]} · 💬 {v[1]}" + (f" · ↗ {v[2]}" if v[2] is not None else ""))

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

# ---------- Rodapé ----------
st.markdown("---")
st.markdown(
    "<div style='text-align: center; color: gray; font-size: 14px; padding-bottom: 20px;'>"
    "> Criador por ☕ castro, kamaroo_"
    "</div>", 
    unsafe_allow_html=True
)