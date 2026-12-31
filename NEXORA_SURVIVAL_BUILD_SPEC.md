# NEXORA SURVIVAL — Contrato de geração do projeto

Este documento define como o NEXORA CORE deve gerar o projeto NEXORA SURVIVAL. Ele é uma especificação de construção para o gerador; não declara que o jogo completo já existe.

## Objetivo

Gerar um projeto Godot 4 real, organizado em arquivos editáveis e exportável em ZIP. O jogo é um sandbox 3D de sobrevivência e exploração, não um RPG nem um simulador de vida.

## Estrutura mínima obrigatória

```text
NEXORA_SURVIVAL/
  project.godot
  README.md
  game_design.json
  scenes/
    Main.tscn
    Player.tscn
    World.tscn
  scripts/
    main.gd
    player.gd
    world_generator.gd
    inventory.gd
    crafting.gd
    save_manager.gd
  assets/
    textures/
    models/
    audio/
  materials/
  data/
```

O gerador pode acrescentar arquivos, mas não deve remover os arquivos essenciais acima.

## Direção visual

- Mundo 3D natural, com materiais e texturas coerentes; não usar visual de blocos como padrão.
- Texturas separadas para grama, terra, rocha, madeira, areia, água, folhas e materiais construídos.
- Quando houver mapas PBR, manter os mapas agrupados por material: albedo, normal, roughness e ambient occlusion.
- Modelos 3D separados para árvores, rochas, plantas, animais, ferramentas, móveis e construções.
- Usar LOD, colisões simplificadas, compressão de textura e limites de distância para manter desempenho em Android.
- Não declarar modelos ou texturas realistas se o projeto só contiver primitivas coloridas.

## Regras de jogo já decididas

- Mundo aberto e infinito por geração procedural; sem opção solo/multiplayer na criação do mundo.
- Multiplayer integrado; até 8 jogadores por mundo. Mundo do anfitrião fica disponível enquanto ele estiver online.
- Sem zumbis, mods, classes, níveis, profissões, salários, dinheiro ou sistemas de RPG.
- Sobrevivência com vida, fome e sede na primeira versão. Temperatura corporal e energia ficam para atualização futura.
- Coleta, inventário por espaços, criação, bancada de trabalho, construção livre, agricultura, animais, pesca, barcos, veículos e exploração.
- Itens de comida não estragam.
- Morte não apaga nem derruba o inventário; retorno à cama definida ou ao ponto inicial.
- Crescimento de plantações e filhotes ocorre somente enquanto o jogador está no mundo.
- Dia de 20 minutos e noite de 10 minutos; para pular a noite, todos os jogadores conectados precisam dormir.

## Requisitos de geração

1. Criar arquivos de projeto válidos para Godot 4, sem caminhos absolutos da máquina do servidor.
2. Manter scripts, cenas, dados e recursos em pastas separadas.
3. Incluir texturas e modelos como arquivos reais quando disponíveis; não substituir silenciosamente recursos pedidos por cubos ou esferas.
4. Criar um manifesto de assets com caminho, tipo, licença/origem e tamanho de cada recurso.
5. Validar caminhos para impedir escrita fora da pasta do projeto.
6. Gerar ZIP contendo a pasta completa do projeto e um README em português.
7. Informar claramente quais sistemas estão implementados, quais são protótipos e quais ainda são planejados.
8. Nunca afirmar que um APK foi compilado ou testado sem resultado real de compilação e teste.

## Critérios de qualidade

- O projeto deve abrir na versão Godot indicada no README.
- A cena principal deve estar definida em project.godot.
- Scripts devem passar por verificação sintática compatível com a versão de Godot usada.
- Recursos referenciados nas cenas devem existir no ZIP.
- O projeto deve ter controles de toque para Android.
- Presets gráficos devem permitir reduzir distância de visão, sombras e densidade de vegetação em celulares mais fracos.

## Status

Esta especificação é a base de trabalho para evoluir o gerador do NEXORA CORE. A implementação dos recursos e a validação do projeto são etapas separadas.
