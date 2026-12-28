# Operar a observação local da deliver-spec

A coleta é opt-in por rodada.
Os relatórios importam uma janela de metadados explicitamente fornecida com `--codex-window`.
O importador é somente leitura e a retomada usa os checkpoints públicos e a mesma janela privada da rodada.

## Ensaio offline em instalação limpa

Na raiz deste checkout de dotfiles, execute com Python 3.14 (ou use `python3` quando ele apontar para a versão instalada).

```sh
python3.14 -B -m unittest tests.test_team_skills_e2e -k test_installed_codex_observation_lifecycle
```

O teste instala cópias das skills em um projeto temporário, usa GitHub simulado e chama o planejador, o dossiê e as métricas pelos scripts instalados.
A mesma fila pede verificação isolada, pausa, volta a exigir verificação, espera pelo CI do head verificado, registra a intenção de merge e aceita a spec após a confirmação de merge e sincronização.
As decisões, as provas e os checkpoints simulados coincidem com a coleta desligada, ligada ou com JSON inválido.
Na pausa, a revisão soma 120 tokens e a verificação fica `open`.
Na retomada, o limite fechado da verificação fica `pending` até aparecer o comentário atribuível.
No fechamento, a revisão e a verificação somam 120 e 37 tokens, respectivamente, inclusive após reimportar a mesma janela.
A cobertura do dossiê é `2/4` porque exibe também a pausa e a intenção de merge, e `execution_usage.token_coverage` é `2/2` porque conta só execuções elegíveis.
O teste procura marcadores privados nas saídas, verifica a recusa de um handoff contaminado e reproduz a desativação e a remoção seletiva do arquivo Codex com um segundo adaptador ainda disponível.

## Conferir uma rodada Codex autorizada

1. Confirme o escopo da rodada e a autorização para ler metadados de uso da execução Codex escolhida.
   Use apenas uma fonte local de metadados reconhecida pelo operador, com origem e limites verificáveis para cada fluxo exportado.
   A skill oferece importação explícita em JSON descrita em [Import Codex observations](SKILL.md#import-codex-observations).
   Se o ambiente não oferecer uma exportação de metadados compatível ou não conseguir vincular a execução à etapa, registre a lacuna e siga a fila normalmente.
2. Em um projeto de ensaio limpo, instale a cópia local da skill.
   Crie o estado da rodada fora do checkout com acesso exclusivo ao proprietário.
   Ajuste `dotfiles` para o caminho do checkout antes de executar.

   ```sh
   dotfiles="$HOME/Projects/dotfiles"
   python3.14 "$dotfiles/setup/install_team_skills.py" --copy --skill deliver-spec
   skill="$PWD/.agents/skills/deliver-spec"
   obs_state=$(mktemp -d "${TMPDIR:-/tmp}/deliver-spec-codex.XXXXXXXX")
   window="$obs_state/codex-window.json"
   (umask 077; touch "$window")
   ```

3. Para a janela v2, mantenha somente os registros `event_msg` com `payload.type == "token_count"` e os três campos numéricos de `payload.info.total_token_usage` da fonte autorizada.
   Preserve a ordem dos registros e represente lacunas identificadas por `null` na posição ausente para impedir que um delta atravesse dados perdidos.
   Associe um identificador privado e estável a cada fluxo exclusivo e mantenha o prefixo original dos registros em toda reexportação.
   Antes de uma etapa, registre a posição zero-based do contador de referência em `start`, com `end: null`, e preencha spec, ticket, PR quando conhecido, etapa, revisão e tentativa.
   Registre em `end` a posição do contador que encerra aquela etapa, inclusive se a operação parar durante uma pausa e o limite final for comprovável.
   Na retomada, preserve o histórico e abra outro limite para uma nova tentativa, revisão ou fluxo exclusivo.
   Preserve estados `open`, `pending`, conflitos e resets quando os dados forem insuficientes para atribuição.
   Trate fluxo sem prova de exclusividade como lacuna, inclusive quando a origem mistura orquestrador e filhos.
4. Use os checkpoints da rodada para preparar `dossier_input.json` conforme [Collect the run dossier](SKILL.md#collect-the-run-dossier).
   Prepare `tickets.json` com uma lista de todos os tickets no escopo e o estado de aceite observado.
   Por exemplo, `[{"id":"#93","accepted":true,"accepted_revision":"b1"}]` representa um ticket aceito após merge confirmado e base sincronizada.
   Use a revisão integrada do ticket em `accepted_revision`.
   Enquanto o aceite estiver pendente, registre `accepted: false` sem `accepted_revision`.
   Execute estes comandos a partir do projeto da rodada com o diretório privado da etapa anterior.
   Se já houver dados locais independentes de coorte, perfil, achados ou uso de outro adaptador, passe-os à [entrada de métricas](SKILL.md#summarize-rework-metrics-and-post-acceptance-regressions).

   ```sh
   (
     umask 077
     python3.14 "$skill/scripts/check_dossier.py" dossier_input.json \
       --codex-window "$window" --json > "$obs_state/dossier.json" &&
     python3.14 - "$obs_state/dossier.json" tickets.json > "$obs_state/metrics_input.json" <<'PY' &&
   import json
   from pathlib import Path
   import sys

   dossier = json.loads(Path(sys.argv[1]).read_text())
   dossier["tickets"] = json.loads(Path(sys.argv[2]).read_text())
   print(json.dumps(dossier))
   PY
     python3.14 "$skill/scripts/summarize_metrics.py" "$obs_state/metrics_input.json" \
       --codex-window "$window" --json > "$obs_state/metrics.json"
   )
   ```

5. Para cada limite `imported`, confirme que spec, ticket, PR, etapa, revisão e tentativa correspondem ao evento autorizado.
   Confira, na fonte autorizada, os contadores inicial e final e a continuidade dos contadores no intervalo.
   Subtraia `start` de `end` separadamente para `input_tokens`, `cached_input_tokens` e `output_tokens` e compare os três deltas à linha do evento em `stage_usage.rows` dos dois relatórios.
   Por exemplo, com os três contadores passando de `(20, 5, 4)` para `(120, 65, 24)`, espere `(100, 60, 20)` e `total_tokens: 120` porque cache é um subconjunto da entrada.
   Verifique que o relatório de um evento exclui os contadores posteriores ao limite final.
   Para vários limites no mesmo fluxo, confira as parcelas por evento e mantenha eventual resíduo da sessão à parte, sem atribuição à força.
   Compare `stage_usage.coverage` nos dois relatórios e `execution_usage.token_coverage` nas métricas aos seus denominadores respectivos.
   Confira os motivos dos limites excluídos em `stage_usage.codex_import.bounds`, como `pending`, `open`, `invalid_counter` ou `ambiguous_binding`.
   Inclua motivo, cobertura e revisão na evidência da conferência local.
   Repita a leitura dos mesmos insumos após a retomada e no fechamento para verificar que a janela repetida não duplica eventos nem inclui trabalho fora dos limites.
6. Registre a conferência como `simulada`, `real` ou `lacuna` no registro privado da rodada.
   Em `real`, guarde contagem de eventos reconciliados sobre elegíveis e as divergências ou exclusões observadas.
   Se a fonte real não foi conferida, registre o ponto faltante, por exemplo `lacuna: fonte Codex real não conferida; ensaio sintético aprovado`.
   Neste ticket a evidência é o ensaio offline, com a conferência Codex real pendente.

## Desativar e limpar o adaptador selecionado

Omita `--codex-window` nos dois comandos para desativar a importação Codex na rodada.
Quando terminar de reproduzir, remova somente o JSON do adaptador selecionado.
Preserve o dossiê da entrega, os checkpoints, a origem Codex e as entradas de outros adaptadores.

```sh
rm -- "$window"
```

O diretório privado pode conter relatórios derivados com medições.
Mantenha-os locais e remova individualmente os arquivos derivados quando deixarem de ser necessários.
Use a saída do planejador e os fatos atribuíveis do dossiê para checkpoints e handoffs.
Compartilhe escopo autorizado, provas, revisão e a lacuna de validação quando pertinente.
Mantenha arquivos de janela, identificadores de fluxo, caminhos privados, contadores, relatórios locais e transcrições fora de comentários, prompts e handoffs.
