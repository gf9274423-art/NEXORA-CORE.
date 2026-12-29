# NEXORA CORE

Aplicação web móvel da NEXORA CORE, construída com FastAPI, Gemini e Godot 4.

## Recursos atuais
- Chat IA com Gemini, histórico e consulta de conhecimentos do Training Lab.
- Chat IA pode criar projetos iniciais de jogos 3D, sites e aplicativos web e entregar ZIP para baixar.
- Criador de jogos Godot 4 com cenário procedural, personagem 3D, colisões, gravidade, câmera em terceira pessoa e controles de toque.
- Seletor de gênero validado: corrida, mundo aberto, RPG, tiro, terror, sobrevivência, aventura, simulador, estratégia, plataforma, esportes e puzzle.
- Painel Evolução para analisar capacidades, lacunas e melhorias possíveis.
- Perfil de desempenho mobile aplicado a pedidos de FPS/otimização.
- Editor IA visual, terminal de diagnóstico com comandos permitidos e Training Lab.
- Fluxo de compilação de APK Android por GitHub Actions.

## Executar
1. Instale dependências: `pip install -r requirements.txt`.
2. Configure `GEMINI_API_KEY` como segredo no servidor.
3. Inicie: `uvicorn main:app --host 0.0.0.0 --port 8000`.

## Limites conhecidos
- Projetos de site/app são bases iniciais responsivas; não incluem automaticamente backend, autenticação, banco de dados, pagamentos ou publicação.
- Jogos gerados são projetos iniciais Godot, não jogos comerciais completos ou ultra-realistas.
- Modelos 3D profissionais, texturas PBR, animações avançadas, multiplayer e física veicular avançada ainda faltam.
- A análise de evolução não modifica o código da própria NEXORA. Alterações de código precisam de revisão e testes antes de publicar.
- O perfil FPS reduz sombras e objetos físicos; não garante uma taxa fixa de quadros em todos os aparelhos.
- APK de teste/debug e APK de release assinado são processos diferentes.

## Compilação Android
A compilação de jogos usa `.github/workflows/build-game-apk.yml`. Configure no servidor `NEXORA_GITHUB_TOKEN` e `NEXORA_GITHUB_REPO` como segredos, com permissões adequadas. A versão final de distribuição exige assinatura release e testes reais em aparelho.

## Testes
Execute `python -m compileall -q .` e `pytest -q`. O GitHub Actions executa essas verificações em pull requests e pushes para main.
