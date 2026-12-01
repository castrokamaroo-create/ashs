# Gerenciador de redes (Instagram + Facebook)

## 1. Instalar
    pip install -r requirements.txt
    cp .env.example .env      # depois preencha o .env
    streamlit run app.py

## 2. Preparar as contas (uma vez)
1. Instagram precisa ser conta **Profissional** (Comercial ou Criador) e estar **vinculada a uma Página do Facebook**.
2. Em developers.facebook.com, crie um app do tipo **Business**. Mantenha em **modo de desenvolvimento** (uso próprio não precisa de revisão).
3. No **Graph API Explorer**, escolha seu app e gere um token de usuário com as permissões:
   `pages_show_list, pages_manage_posts, pages_read_engagement, instagram_basic, instagram_content_publish`
4. Troque pelo token de longa duração (documentação: "Access Tokens > Long-Lived").
5. Chame `GET /me/accounts`: copie o `id` da Página (META_PAGE_ID) e o `access_token` dela (META_PAGE_TOKEN; o da Página não expira se vier de um token de longa duração).
6. Chame `GET /{id-da-pagina}?fields=instagram_business_account`: copie o `id` (META_IG_USER_ID).
7. Crie conta gratuita no **Cloudinary**: copie o *cloud name* (CLOUDINARY_CLOUD) e crie um *upload preset* do tipo **unsigned** (CLOUDINARY_PRESET). O Instagram só publica imagens a partir de uma URL pública.

## 3. Observações
- O agendamento só roda com o programa aberto. Para ficar 24h, hospede num servidor (Railway, Render, VPS).
- Os nomes das telas do Meta mudam com frequência; se algo não bater, siga a documentação oficial.
- O X (Twitter) fica para a próxima etapa, pois a API é paga.
