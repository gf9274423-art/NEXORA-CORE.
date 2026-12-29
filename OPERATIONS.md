# Operação e manutenção da NEXORA CORE

## Versão e histórico
- A versão da aplicação é informada por `NEXORA_VERSION` (padrão: `1.4.0`).
- O endpoint público `GET /system/version` informa versão, revisão do GitHub e estado/tamanho do banco.
- O GitHub mantém o histórico de commits e os fluxos de CI validam cada atualização antes de ela ser aceita.

## Backups do banco de dados
O backup usa a API online do SQLite, verifica o arquivo com `PRAGMA quick_check` e mantém os últimos sete arquivos por padrão.

Em produção, configure:
- `NEXORA_BACKUP_DIR=/data/nexora-backups`
- `NEXORA_BACKUP_RETENTION=7`
- `NEXORA_ADMIN_TOKEN` com um segredo longo e aleatório.

**Importante:** monte um volume persistente do Railway em `/data` antes de usar o diretório acima. Sem volume persistente, os backups locais podem ser perdidos quando o serviço for recriado.

Para criar um backup, envie um POST para `/system/backup` com o cabeçalho `X-Nexora-Admin-Token`. O endpoint não disponibiliza o banco para usuários comuns; exige o segredo administrativo e retorna somente o nome, tamanho e resultado da verificação.

## Otimização SQLite
A inicialização ativa WAL, sincronização NORMAL, índices para consultas por conta e classificação de feedback, e executa `PRAGMA optimize`.

## APK Android
O fluxo de build produz artefatos instaláveis para teste. Para uma distribuição de produção com atualizações contínuas, é necessário assinar todas as versões com o mesmo keystore privado de release e manter suas credenciais em segredos do GitHub Actions. Nunca armazene o keystore ou senhas no repositório.
