# NEXORA CORE para Android

Este projeto Android é um aplicativo WebView que abre a versão online oficial da NEXORA CORE:
https://nexora-core-production-d086e18c.up.railway.app/

## Gerar APK
1. Abra GitHub → Actions.
2. Escolha **Build NEXORA CORE Android APK**.
3. Toque em **Run workflow**.
4. Quando terminar com sucesso, abra o resultado e baixe o artefato **NEXORA-CORE-Android-APK**.
5. Extraia o ZIP e instale o arquivo `app-debug.apk` no Android.

O APK de debug serve para instalação e testes. Para publicar na Play Store, será necessário gerar uma versão de release assinada com uma chave de assinatura própria.

O aplicativo precisa de internet porque usa a versão online da NEXORA CORE.
