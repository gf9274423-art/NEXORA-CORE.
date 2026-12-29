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

## APK Android de produção
O aplicativo Android usa versionamento `versionCode=2` e `versionName=1.4.0`. O fluxo sempre compila e publica um APK debug para testes. Para produzir um APK de release assinado com uma chave persistente, cadastre estes quatro GitHub Actions secrets no repositório:
- `ANDROID_KEYSTORE_BASE64`: conteúdo Base64 do arquivo JKS/keystore de release.
- `ANDROID_KEYSTORE_PASSWORD`: senha do keystore.
- `ANDROID_KEY_ALIAS`: alias da chave.
- `ANDROID_KEY_PASSWORD`: senha da chave.

No GitHub: Settings → Secrets and variables → Actions → New repository secret. Mantenha uma cópia segura do keystore e das senhas. Perder a chave impede publicar atualizações assinadas com a mesma identidade. Sem esses segredos, o fluxo não publica um release de produção; publica apenas o APK debug para teste.
