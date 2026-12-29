# NEXORA CORE

Aplicação web móvel da NEXORA CORE, construída com FastAPI e Gemini.

## Executar

1. Instale as dependências: `pip install -r requirements.txt`.
2. Configure a variável de ambiente `GEMINI_API_KEY` com sua chave da API Gemini.
3. Inicie: `uvicorn main:app --host 0.0.0.0 --port 8000`.
4. Abra a URL do servidor no celular.

A chave Gemini deve ser configurada nas variáveis secretas do serviço de hospedagem. Nunca coloque a chave diretamente no código ou no GitHub.

## Recursos atuais

- Chat com Gemini (quando a chave estiver configurada).
- Training Lab para salvar e remover conhecimentos em SQLite.
- Histórico de conversas.
- Interface adaptada para celular.
- Endpoint de estado em `/health`.

## Importante

O Training Lab e o histórico estão sem autenticação nesta versão, conforme a configuração solicitada para o ambiente pessoal. Não exponha a aplicação publicamente com dados privados sem adicionar autenticação. A criação de APK Android e a geração automática de projetos completos ainda não estão implementadas nesta versão.
