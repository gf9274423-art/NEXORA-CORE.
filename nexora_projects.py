import html
import json
import re
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from nexora_accounts import connect, current_user

router = APIRouter(tags=["projects"])
ROOT = Path(__file__).resolve().parent
PROJECTS_DIR = ROOT / "nexora_projects" / "web"

class WebProjectRequest(BaseModel):
    title: str = Field(default="Projeto NEXORA", min_length=1, max_length=60)
    description: str = Field(min_length=5, max_length=4000)
    kind: str = Field(pattern="^(site|app)$")

def safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()[:42] or "projeto_nexora"

def suggest_project_title(description: str, kind: str) -> str:
    names = {
        "anime": "Anime NEXORA",
        "store": "Loja NEXORA",
        "restaurant": "Cardápio NEXORA",
        "tasks": "Tarefas NEXORA",
        "portfolio": "Portfólio NEXORA",
        "blog": "Blog NEXORA",
        "booking": "Agendamentos NEXORA",
        "landing": "App NEXORA" if kind == "app" else "Site NEXORA",
    }
    return names[detect_template(description)]

def detect_template(description: str) -> str:
    text = description.lower()
    rules = [
        ("anime", ("anime", "episódio", "episodios", "animação japonesa")),
        ("store", ("loja", "e-commerce", "ecommerce", "vender", "carrinho", "produto")),
        ("restaurant", ("restaurante", "cardápio", "cardapio", "pedido", "delivery", "lanchonete")),
        ("tasks", ("tarefas", "to-do", "todo", "lista de tarefas", "produtividade")),
        ("portfolio", ("portfólio", "portfolio", "currículo", "curriculo", "meus trabalhos")),
        ("blog", ("blog", "notícias", "noticias", "artigos", "publicações")),
        ("booking", ("agendamento", "agenda", "reservas", "marcar horário", "marcar horario")),
    ]
    for name, words in rules:
        if any(word in text for word in words):
            return name
    return "landing"

def build_page(title: str, description: str, kind: str, template: str) -> tuple[str, list[str], list[str]]:
    safe_title = html.escape(title)
    safe_description = html.escape(description)
    label = "Aplicativo web" if kind == "app" else "Site"
    common_css = """
:root{color-scheme:dark;--bg:#090909;--panel:#171717;--line:#333;--text:#f5f5f5;--muted:#aaa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px system-ui,Arial,sans-serif}
header{position:sticky;top:0;background:#090909ed;border-bottom:1px solid var(--line);padding:16px 5%;display:flex;justify-content:space-between;align-items:center;z-index:3}
main{max-width:1080px;margin:38px auto;padding:20px}.muted{color:var(--muted)}.hero{padding:30px 0 24px}
h1{font-size:clamp(32px,7vw,58px);line-height:1.05;margin:10px 0}h2{margin-top:30px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:18px}
button,input,select,textarea{font:inherit;border-radius:10px;padding:11px 13px;border:1px solid #555;background:#101010;color:var(--text)}
button{background:#f5f5f5;color:#090909;border:0;font-weight:700;cursor:pointer}
button.secondary{background:#252525;color:#fff;border:1px solid #555}
input{width:min(100%,420px)}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
small{color:var(--muted)}.pill{display:inline-block;border:1px solid #555;border-radius:99px;padding:5px 10px;color:#ccc;font-size:12px}
.notice{padding:12px;border:1px solid #555;border-radius:10px;color:#ccc;margin:14px 0}
footer{border-top:1px solid var(--line);padding:25px 5%;color:#888}
@media(max-width:600px){main{margin:16px auto;padding:16px}header{padding:14px 16px}}
"""
    scripts = ""
    features: list[str] = []
    files = ["index.html", "README.md"]
    if template == "anime":
        features = ["Catálogo demonstrativo de títulos", "Busca por nome", "Filtro por categoria", "Lista pessoal salva no dispositivo", "Ficha de detalhes"]
        body = """
<section class="hero"><span class="pill">CATÁLOGO DE ANIME</span><h1>Descubra sua próxima história.</h1><p class="muted">Catálogo demonstrativo criado a partir do seu pedido. Adicione seus próprios títulos e links autorizados.</p></section>
<div class="row"><input id="search" placeholder="Buscar anime..." aria-label="Buscar anime"><select id="genre"><option value="">Todos os gêneros</option><option>Ação</option><option>Fantasia</option><option>Comédia</option><option>Aventura</option></select><button class="secondary" id="savedOnly">Minha lista</button></div>
<section class="grid" id="catalog" aria-live="polite" style="margin-top:20px"></section><div class="panel" id="details" hidden style="margin-top:18px"></div>
<div class="notice">A NEXORA criou a interface e os recursos de catálogo. Reprodução de episódios exige que você conecte fontes de vídeo com autorização/licença; nenhum conteúdo protegido foi copiado ou incorporado.</div>
"""
        scripts = """
const titles=[
{name:'Aventura nas Estrelas',genre:'Aventura',about:'Uma equipe explora mundos desconhecidos.'},
{name:'Lendas da Academia',genre:'Ação',about:'Jovens treinam para dominar habilidades especiais.'},
{name:'Reino das Criaturas',genre:'Fantasia',about:'Uma jornada por um reino fantástico.'},
{name:'Dias de Comédia',genre:'Comédia',about:'Histórias leves de amizade e confusão.'},
{name:'Guardião da Lua',genre:'Ação',about:'Um guardião protege sua cidade.'},
{name:'Bosque Encantado',genre:'Fantasia',about:'Mistérios escondidos em uma floresta.'}
];
const saved=new Set(JSON.parse(localStorage.getItem('nexoraAnimeSaved')||'[]'));
function render(){const q=document.getElementById('search').value.toLowerCase();const g=document.getElementById('genre').value;const only=document.getElementById('savedOnly').dataset.on==='1';const list=titles.filter(x=>(x.name.toLowerCase().includes(q))&&(!g||x.genre===g)&&(!only||saved.has(x.name)));document.getElementById('catalog').innerHTML=list.map(x=>'<article class="card"><span class="pill">'+x.genre+'</span><h3>'+x.name+'</h3><p class="muted">'+x.about+'</p><div class="row"><button data-open="'+x.name+'">Detalhes</button><button class="secondary" data-save="'+x.name+'">'+(saved.has(x.name)?'Salvo':'＋ Minha lista')+'</button></div></article>').join('')||'<p class="muted">Nenhum título encontrado.</p>'}
document.getElementById('search').addEventListener('input',render);document.getElementById('genre').addEventListener('change',render);document.getElementById('savedOnly').addEventListener('click',e=>{e.currentTarget.dataset.on=e.currentTarget.dataset.on==='1'?'0':'1';render()});
document.getElementById('catalog').addEventListener('click',e=>{const name=e.target.dataset.open||e.target.dataset.save;if(!name)return;const item=titles.find(x=>x.name===name);if(e.target.dataset.save){saved.has(name)?saved.delete(name):saved.add(name);localStorage.setItem('nexoraAnimeSaved',JSON.stringify([...saved]));render();return}const box=document.getElementById('details');box.hidden=false;box.innerHTML='<h2>'+item.name+'</h2><p>'+item.about+'</p><p class="muted">Área preparada para conectar episódios e fontes licenciadas.</p><button class="secondary" id="closeDetails">Fechar</button>';document.getElementById('closeDetails').onclick=()=>box.hidden=true});render();
"""
    elif template == "store":
        features = ["Vitrine de produtos", "Busca e filtro", "Carrinho com quantidades", "Total calculado", "Carrinho salvo no dispositivo"]
        body = """
<section class="hero"><span class="pill">LOJA ONLINE</span><h1>Uma vitrine pronta para vender.</h1><p class="muted">Edite os produtos de demonstração e conecte um meio de pagamento antes de vender.</p></section>
<div class="row"><input id="search" placeholder="Buscar produto"><span id="cartCount" class="pill">Carrinho: 0</span></div><section class="grid" id="products" style="margin-top:20px"></section>
<section class="panel" style="margin-top:22px"><h2>Meu carrinho</h2><div id="cart"></div><strong id="total">Total: R$ 0,00</strong><p><button id="checkout">Finalizar pedido demonstrativo</button></p><p class="muted" id="message" aria-live="polite"></p></section>
"""
        scripts = """
const products=[{id:1,name:'Produto de exemplo A',price:49.9},{id:2,name:'Produto de exemplo B',price:79.9},{id:3,name:'Produto de exemplo C',price:29.9},{id:4,name:'Produto de exemplo D',price:119.9}];let cart=JSON.parse(localStorage.getItem('nexoraCart')||'{}');
function money(v){return v.toLocaleString('pt-BR',{style:'currency',currency:'BRL'})}
function render(){const q=document.getElementById('search').value.toLowerCase();document.getElementById('products').innerHTML=products.filter(p=>p.name.toLowerCase().includes(q)).map(p=>'<article class="card"><span class="pill">DEMONSTRAÇÃO</span><h3>'+p.name+'</h3><p>'+money(p.price)+'</p><button data-add="'+p.id+'">Adicionar ao carrinho</button></article>').join('');const entries=products.filter(p=>cart[p.id]);document.getElementById('cart').innerHTML=entries.map(p=>'<p>'+p.name+' × '+cart[p.id]+' <button class="secondary" data-remove="'+p.id+'">−</button></p>').join('')||'<p class="muted">Seu carrinho está vazio.</p>';const count=Object.values(cart).reduce((a,b)=>a+b,0),total=entries.reduce((a,p)=>a+p.price*cart[p.id],0);document.getElementById('cartCount').textContent='Carrinho: '+count;document.getElementById('total').textContent='Total: '+money(total);localStorage.setItem('nexoraCart',JSON.stringify(cart))}
document.getElementById('search').oninput=render;document.getElementById('products').onclick=e=>{if(e.target.dataset.add){const id=e.target.dataset.add;cart[id]=(cart[id]||0)+1;render()}};document.getElementById('cart').onclick=e=>{if(e.target.dataset.remove){const id=e.target.dataset.remove;cart[id]--;if(cart[id]<=0)delete cart[id];render()}};document.getElementById('checkout').onclick=()=>document.getElementById('message').textContent='Pedido demonstrativo. Integre pagamento e backend para receber pedidos reais.';render();
"""
    elif template == "restaurant":
        features = ["Cardápio por itens", "Adicionar e remover pedidos", "Resumo do pedido", "Formulário de contato demonstrativo"]
        body = """
<section class="hero"><span class="pill">CARDÁPIO DIGITAL</span><h1>Seu próximo pedido começa aqui.</h1><p class="muted">Itens de demonstração: substitua nomes e preços pelos do seu estabelecimento.</p></section>
<div class="grid" id="menu"></div><section class="panel" style="margin-top:20px"><h2>Seu pedido</h2><div id="order"></div><p id="sum"></p><button id="send">Preparar pedido</button><p id="message" class="muted"></p></section>
"""
        scripts = """
const menu=[{id:1,name:'Lanche de exemplo',price:22},{id:2,name:'Prato do dia',price:31},{id:3,name:'Sobremesa',price:12},{id:4,name:'Bebida',price:7}];let order={};function render(){document.getElementById('menu').innerHTML=menu.map(x=>'<article class="card"><h3>'+x.name+'</h3><p>R$ '+x.price.toFixed(2).replace('.',',')+'</p><button data-add="'+x.id+'">Adicionar</button></article>').join('');const chosen=menu.filter(x=>order[x.id]);document.getElementById('order').innerHTML=chosen.map(x=>'<p>'+x.name+' × '+order[x.id]+' <button class="secondary" data-sub="'+x.id+'">−</button></p>').join('')||'<p class="muted">Nenhum item.</p>';document.getElementById('sum').textContent='Total: R$ '+chosen.reduce((a,x)=>a+x.price*order[x.id],0).toFixed(2).replace('.',',')}document.getElementById('menu').onclick=e=>{if(e.target.dataset.add){let id=e.target.dataset.add;order[id]=(order[id]||0)+1;render()}};document.getElementById('order').onclick=e=>{if(e.target.dataset.sub){let id=e.target.dataset.sub;order[id]--;if(!order[id])delete order[id];render()}};document.getElementById('send').onclick=()=>document.getElementById('message').textContent=Object.keys(order).length?'Pedido montado. Conecte WhatsApp ou backend para enviá-lo.':'Adicione um item primeiro.';render();
"""
    elif template == "tasks":
        features = ["Criar tarefas", "Marcar tarefas concluídas", "Excluir tarefas", "Salvar automaticamente no dispositivo"]
        body = """
<section class="hero"><span class="pill">ORGANIZADOR PESSOAL</span><h1>Organize suas tarefas.</h1><p class="muted">Suas tarefas ficam salvas neste dispositivo.</p></section>
<div class="row"><input id="taskInput" placeholder="Escreva uma tarefa"><button id="addTask">Adicionar</button></div><section class="panel" style="margin-top:20px"><div id="tasks"></div><p id="remaining" class="muted"></p></section>
"""
        scripts = """
let tasks=JSON.parse(localStorage.getItem('nexoraTasks')||'[]');function render(){document.getElementById('tasks').innerHTML=tasks.map((t,i)=>'<p><label><input style="width:auto" type="checkbox" data-done="'+i+'" '+(t.done?'checked':'')+'> '+t.text+'</label> <button class="secondary" data-del="'+i+'">Excluir</button></p>').join('')||'<p class="muted">Nenhuma tarefa ainda.</p>';document.getElementById('remaining').textContent=tasks.filter(t=>!t.done).length+' pendente(s)';localStorage.setItem('nexoraTasks',JSON.stringify(tasks))}document.getElementById('addTask').onclick=()=>{const el=document.getElementById('taskInput'),v=el.value.trim();if(v){tasks.push({text:v,done:false});el.value='';render()}};document.getElementById('tasks').onchange=e=>{if(e.target.dataset.done!==undefined){tasks[+e.target.dataset.done].done=e.target.checked;render()}};document.getElementById('tasks').onclick=e=>{if(e.target.dataset.del!==undefined){tasks.splice(+e.target.dataset.del,1);render()}};render();
"""
    elif template == "portfolio":
        features = ["Apresentação profissional", "Seção de projetos", "Contato por e-mail configurável"]
        body = """
<section class="hero"><span class="pill">PORTFÓLIO</span><h1>Mostre seu trabalho ao mundo.</h1><p class="muted">Personalize seu nome, descrição, projetos e contato.</p></section><section class="grid"><article class="card"><h2>Sobre mim</h2><p>Escreva aqui sua apresentação e suas habilidades.</p></article><article class="card"><h2>Projetos</h2><p>Adicione imagens, links e descrições dos seus trabalhos.</p></article><article class="card"><h2>Contato</h2><p>Configure seu e-mail profissional ou redes sociais.</p></article></section>
"""
        scripts = ""
    elif template == "blog":
        features = ["Lista de artigos demonstrativos", "Busca por título", "Leitura em painel"]
        body = """
<section class="hero"><span class="pill">PUBLICAÇÕES</span><h1>Ideias, notícias e histórias.</h1><p class="muted">Gerencie seus artigos e personalize o conteúdo.</p></section><input id="search" placeholder="Buscar artigo"><section class="grid" id="articles" style="margin-top:18px"></section><article class="panel" id="reader" hidden></article>
"""
        scripts = """
const posts=[{t:'Como começar um projeto',d:'Organize a ideia, defina o público e construa uma primeira versão.'},{t:'Design simples e funcional',d:'Uma boa experiência começa com clareza e navegação fácil.'},{t:'Próximos passos',d:'Teste com pessoas reais e melhore com base no retorno.'}];function render(){const q=document.getElementById('search').value.toLowerCase();document.getElementById('articles').innerHTML=posts.filter(p=>p.t.toLowerCase().includes(q)).map((p,i)=>'<article class="card"><h3>'+p.t+'</h3><button data-read="'+i+'">Ler artigo</button></article>').join('')}document.getElementById('search').oninput=render;document.getElementById('articles').onclick=e=>{if(e.target.dataset.read!==undefined){const p=posts[+e.target.dataset.read],r=document.getElementById('reader');r.hidden=false;r.innerHTML='<h2>'+p.t+'</h2><p>'+p.d+'</p>'}};render();
"""
    elif template == "booking":
        features = ["Formulário de agendamento", "Validação de campos", "Confirmação demonstrativa"]
        body = """
<section class="hero"><span class="pill">AGENDAMENTO</span><h1>Escolha um horário.</h1><p class="muted">Formulário demonstrativo. Conecte calendário e notificações para reservas reais.</p></section><section class="panel"><form id="booking"><p><input name="name" placeholder="Seu nome" required></p><p><input name="email" type="email" placeholder="Seu e-mail" required></p><p><input name="date" type="date" required></p><p><input name="time" type="time" required></p><button>Solicitar horário</button></form><p id="message" aria-live="polite"></p></section>
"""
        scripts = """
document.getElementById('booking').onsubmit=e=>{e.preventDefault();const d=new FormData(e.currentTarget);document.getElementById('message').textContent='Solicitação demonstrativa para '+d.get('date')+' às '+d.get('time')+'. Conecte um servidor para confirmar a reserva.'};
"""
    else:
        features = ["Página inicial responsiva", "Seções de apresentação", "Botão de ação com resposta", "Navegação por âncoras"]
        body = """
<section class="hero"><span class="pill">PROJETO PERSONALIZÁVEL</span><h1>Transforme sua ideia em presença digital.</h1><p class="muted">Uma estrutura inicial para apresentar seu serviço, produto ou projeto.</p><a href="#sobre"><button>Conhecer</button></a></section><section class="grid" id="sobre"><article class="card"><h2>Sobre</h2><p>Apresente sua ideia e o que ela oferece.</p></article><article class="card"><h2>Recursos</h2><p>Explique os principais benefícios para seu público.</p></article><article class="card"><h2>Contato</h2><p>Adicione seus canais de atendimento.</p></article></section>
"""
        scripts = ""
    page = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#090909"><title>__TITLE__</title><style>__CSS__</style></head><body><header><strong>NEXORA PROJECT</strong><span class="pill">__LABEL__</span></header><main>__BODY__</main><footer>Projeto inicial criado pela NEXORA CORE · Edite os textos e conecte seus serviços.</footer><script>__SCRIPT__</script></body></html>"""
    body += '<section class="panel"><h2>Pedido original</h2><p>' + safe_description + '</p></section>'
    page = page.replace("__TITLE__", safe_title).replace("__CSS__", common_css).replace("__LABEL__", label).replace("__BODY__", body).replace("__SCRIPT__", scripts)
    return page, features, files

def create_web_project(data: WebProjectRequest):
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    template = detect_template(data.description)
    slug = safe_slug(data.title) + "_" + uuid.uuid4().hex[:6]
    folder = PROJECTS_DIR / slug
    folder.mkdir(parents=True, exist_ok=False)
    page, features, files = build_page(data.title, data.description, data.kind, template)
    (folder / "index.html").write_text(page, encoding="utf-8")
    readme = (
        "# " + data.title + "\n\n" + ("Aplicativo web" if data.kind == "app" else "Site") +
        " gerado pela NEXORA CORE.\n\nPedido: " + data.description +
        "\n\nModelo utilizado: " + template + "\n\nRecursos implementados:\n" +
        "".join("- " + item + "\n" for item in features) +
        "\nObservação: recursos demonstrativos funcionam localmente. Login multiusuário, pagamentos, envio real de pedidos, "
        "reprodução de mídia e sincronização exigem integrações e serviços próprios.\n"
    )
    (folder / "README.md").write_text(readme, encoding="utf-8")
    archive = PROJECTS_DIR / (slug + ".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in folder.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(folder))
    return {"success": True, "project": slug, "kind": data.kind, "template": template,
            "features": features, "files": files, "download_url": f"/projects/download/{slug}",
            "preview_url": f"/projects/preview/{slug}"}

@router.post("/projects/create")
def generate_web_project(data: WebProjectRequest, request: Request):
    user = current_user(request)
    try:
        result = create_web_project(data)
        from datetime import datetime, timezone
        with connect() as db:
            db.execute("INSERT INTO projects(user_id,name,project_type,download_url,created_at) VALUES(?,?,?,?,?)",
                       (user["id"], result["project"], data.kind, result["download_url"], datetime.now(timezone.utc).isoformat()))
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Não foi possível criar o projeto web.") from exc

@router.get("/projects/preview/{slug}")
def preview_web_project(slug: str, request: Request):
    user = current_user(request)
    if not re.fullmatch(r"[a-z0-9_-]{1,60}", slug):
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")
    with connect() as db:
        owned = db.execute("SELECT 1 FROM projects WHERE user_id=? AND name=? AND project_type IN ('site','app')",
                           (user["id"], slug)).fetchone()
    page = PROJECTS_DIR / slug / "index.html"
    if owned is None or not page.is_file():
        raise HTTPException(status_code=404, detail="Projeto não encontrado na sua conta.")
    return FileResponse(page, media_type="text/html")

@router.get("/projects/download/{slug}")
def download_web_project(slug: str, request: Request):
    user = current_user(request)
    if not re.fullmatch(r"[a-z0-9_-]{1,60}", slug):
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")
    safe = slug
    with connect() as db:
        owned = db.execute("SELECT 1 FROM projects WHERE user_id=? AND name=? AND project_type IN ('site','app')",
                           (user["id"], safe)).fetchone()
    if owned is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado na sua conta.")
    archive = PROJECTS_DIR / f"{safe}.zip"
    if not archive.is_file():
        raise HTTPException(status_code=404, detail="Arquivo do projeto não encontrado.")
    return FileResponse(archive, filename=archive.name, media_type="application/zip")
