# NEXORA CORE

Aplicação web móvel da NEXORA CORE, construída com FastAPI, Gemini e Godot 4.

## Recursos
- Chat IA com Gemini e histórico em SQLite.
- Training Lab para salvar e consultar conhecimentos.
- Criador de projetos de jogos 3D para Godot 4.
- Cenário procedural com iluminação, colisões, personagem 3D e câmera em terceira pessoa.
- Controles por toque para celular e controles de teclado para testes.
- Exportação do projeto em ZIP.
- Fluxo de compilação de APK Android por GitHub Actions.

## Executar
1. Instale as dependências: `pip install -r requirements.txt`.
2. Configure `GEMINI_API_KEY` nas variáveis do servidor.
3. Inicie: `uvicorn main:app --host 0.0.0.0 --port 8000`.

## Criar jogos
Use a aba **Criar jogos** na interface. A API também oferece:
- `POST /games/create`
- `GET /games`
- `GET /games/download/{slug}`
- `POST /games/build-apk/{slug}`

O projeto gerado é um ponto de partida 3D funcional, não um jogo comercial completo. Recursos avançados como multiplayer, modelos artísticos exclusivos, animações complexas, missões e física veicular ainda precisam ser desenvolvidos por projeto.

## Compilação APK na nuvem
A compilação usa o workflow `.github/workflows/build-game-apk.yml`. Para o botão **Gerar APK Android** funcionar, configure no serviço de hospedagem:
- `NEXORA_GITHUB_TOKEN`: token de acesso com permissão de escrita em Contents e Actions no repositório.
- `NEXORA_GITHUB_REPO`: nome completo no formato `proprietario/repositorio`.

O token deve ser guardado como segredo do serviço, nunca no código ou no GitHub. Depois de integrar este PR à branch principal, a NEXORA envia o projeto para a branch `nexora-games`, inicia o workflow e publica o APK de teste em GitHub Actions → Artifacts. É necessário validar a imagem de compilação e a exportação Android na primeira execução.

O APK gerado é de teste/debug. Publicação na Play Store exige assinatura de release e configuração própria.

## Segurança e limites
- Training Lab e histórico estão sem autenticação nesta versão, conforme solicitado para o ambiente pessoal. Não exponha dados privados publicamente sem adicionar autenticação.
- Sem `GEMINI_API_KEY`, o criador usa o cenário 3D padrão.
- A geração de jogos é baseada em um template Godot com parâmetros adaptados pela IA; não promete produzir automaticamente qualquer jogo completo ou AAA.
- A chave Gemini e o token GitHub devem ser configurados como segredos na hospedagem.
