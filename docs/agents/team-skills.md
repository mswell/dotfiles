# Skills do time para Codex e pi

Comece pela entrada que corresponde ao trabalho disponível.
Uma issue pronta vai direto para entrega, e um PR já aberto pode ir direto para verificação.

| Entrada | Codex | pi | Saída |
| --- | --- | --- | --- |
| Ideia que precisa de escolhas | `$grill-me` | `/skill:grill-me` | Acordo sobre o comportamento esperado |
| Iniciativa com decisões entre sessões | `$wayfinder` | `/skill:wayfinder` | Mapa e decisões no tracker |
| Pedido definido | `$prepare-issue` | `/skill:prepare-issue` | Issue com consumidor, interface e aceite verificável |
| Issue pronta | `$deliver-issue` | `/skill:deliver-issue` | Mudança testada, com rascunho local ou PR quando solicitado |
| Spec no GitHub com tickets e dependências | `$deliver-spec` | `/skill:deliver-spec` | Entrega sequencial com verificação isolada e auto-merge protegido |
| Revisão avulsa de um diff, branch ou PR | `$team-code-review` | `/skill:team-code-review` | Achados por impacto para o autor |
| PR aberto | `$verify-pr` | `/skill:verify-pr` | Parecer independente sobre a revisão verificada |
| Spec com jornadas integradas (revisão candidata ou base final) | `$verify-spec` | `/skill:verify-spec` | Aceite funcional independente por critério da spec |

Por exemplo, no pi, use `/skill:deliver-issue <URL da issue>` ou `/skill:verify-spec <URL da spec>`.
Em uma sessão nova de Codex, use `$verify-pr <URL do PR>` ou `$verify-spec <URL da spec>`.
No Claude Code (via `npx skills`), carregue a skill correspondente a partir de `.agents/skills/<skill>/SKILL.md` em uma sessão limpa.
O tech lead decide o merge com o parecer e os checks da revisão atual.

## Verificação de PR, aceite integrado e avaliação pós-entrega

| Camada | Ferramenta / skill | Escopo e revisão avaliada | O que prova | O que **não** substitui |
| --- | --- | --- | --- | --- |
| **Verificação de PR** | `verify-pr` (e `verify_ab_reports.py`) | Um PR individual: compara base comum vs head do PR (e integração candidata quando disponível) em sessão independente do autor | Se a mudança daquele ticket atende seus critérios e não regride o comportamento observado no PR | Não garante que múltiplos tickets integrados funcionem juntos nem cobre critérios da spec pai omitidos nos tickets |
| **Aceite integrado** | `verify-spec` (e `verify_spec_journeys.py`) | Jornadas transversais da spec pai em revisão `candidate` ou `final_base` explicitamente identificada, sem herdar evidências dos tickets | Se todos os critérios do pai passam de ponta a ponta (incluindo wiring entre componentes e critérios omitidos) naquela revisão exata | Não altera código, não publica/reverte PRs e não declara produção validada (`production_validated: false`) |
| **Avaliação pós-entrega** | `summarize_metrics.py` / observação pós-aceite | Histórico de rodadas do dossiê + janela de observação posterior ao aceite | Retrabalho da entrega (aceite inicial, correções, inconclusivos, intervenção humana) e regressões posteriores ligadas a jornadas e revisões com evidência | Não substitui `verify-pr` nem `verify-spec`, não acessa produção nem coleta telemetria externa; ausência de acompanhamento não equivale a zero regressões |

## Auxiliares executáveis das skills

Cada skill empacota seus scripts em `<diretório-da-skill>/scripts/`. Em uma instalação limpa (cópia ou symlink em `.agents/skills/`), execute os auxiliares a partir da pasta instalada sem depender do checkout original do `dotfiles`:

| Skill | Auxiliar relativo | Uso principal |
| --- | --- | --- |
| `prepare-issue` | `scripts/check_journey_map.py` | Valida mapa de jornadas da spec (ou issue avulsa), detecta lacunas de cobertura e chaves duplicadas |
| `deliver-issue` | `scripts/check_repro_brief.py` | Valida reprodução de bug, hipótese com evidência, restrição histórica e comparação local de alternativas |
| `team-code-review` | `scripts/check_review_findings.py` | Valida achados de revisão (corridas assíncronas, relaxamento de limiares/testes e fronteiras de revisão) |
| `verify-pr` | `scripts/verify_ab_reports.py` | Compara fixture A/B com referências independentes (`--fixture` e `--reference-dir` explícitos fora do checkout) |
| `deliver-spec` | `scripts/check_frames.py` | Compara inventário aprovado de frames com capturas de evidência por ID estável |
| `deliver-spec` | `scripts/check_dossier.py` | Valida autoria, modalidade de revisão, histórico de mudanças de head, escopo de handoff e higiene sem logs privados |
| `deliver-spec` | `scripts/plan_next_action.py` | Calcula deterministicamente a próxima ação da fila em modo somente leitura a partir do snapshot do GitHub |
| `deliver-spec` | `scripts/route_learnings.py` | Encaminha aprendizados comprovados do dossiê para guardas executáveis ou regras em modo somente leitura |
| `deliver-spec` | `scripts/summarize_metrics.py` | Resume métricas de retrabalho e regressões pós-aceite em modo somente leitura |
| `verify-spec` | `scripts/verify_spec_journeys.py` | Executa jornadas integradas da spec contra revisão explícita (`--spec-map`, `--fixture` e `--reference-dir` explícitos fora do checkout; validação de frames funciona mesmo sem `deliver-spec` instalado) |

## Entrega e verificação

Em `prepare-issue`, registre o ponto de entrada público por onde o consumidor observa o resultado.
Para uma promessa de qualidade agregada em IA, combinem também conjunto de avaliação, métrica e limiar.
Quando o trabalho vier de uma spec pai, mapeie cada critério com chave estável, consumidor, entrada, estado inicial, ação, resultado esperado, propriedades preservadas, interface de teste, tickets vinculados e onde demonstrar a jornada completa (validável com `.agents/skills/prepare-issue/scripts/check_journey_map.py`).
Issues avulsas já completas continuam utilizáveis sem exigir uma spec.

Em `deliver-issue`, a interface acordada na issue conduz o TDD: reproduzir o comportamento em um teste, vê-lo falhar pelo motivo esperado, fazer a menor mudança que o deixe verde e repetir por comportamento.
Para bugs, registre antes da implementação a reprodução na interface acordada, a hipótese sustentada por evidência, a restrição histórica pertinente (ou a lacuna explícita quando a história for desconhecida) e o comportamento preservado.
Quando existirem alternativas plausíveis, compare o menor experimento, custo, reversibilidade e impacto no produto em análise local (sem exigir arena, agentes paralelos ou três implementações); correções diretas pulam essa etapa (validável com `.agents/skills/deliver-issue/scripts/check_repro_brief.py`).
A revisão do diff cobre a aderência à issue e às convenções do projeto.
O autor exercita o caminho real e inclui a evidência no rascunho local ou no PR, conforme o pedido de entrega.
Na entrega local, a skill indica o worktree e a branch de destino.

Ao escolher a base e antes de publicar, a `deliver-issue` confere se a entrega depende de uma mudança que ainda está em um PR aberto.
Em modo spec, uma dependência presente só em PR aberto retorna ao pai com o contrato ausente, sem trocar a base nem criar uma pilha.
No modo avulso, se a #102 precisar de um contrato que só existe no #101, a skill mostra a dependência e sugere abrir a #102 com base na branch do #101.
A base muda para a branch do PR pai quando você confirma o empilhamento.
Quando o pai entra, o PR filho passa a apontar para o destino original em uma atualização posterior.
Alterar o mesmo arquivo pode indicar risco de conflito. A sugestão de empilhar exige uma dependência concreta.

Depois dos testes do autor, a `deliver-issue` chama `/team-code-review` em um subagente com contexto novo.
O revisor recebe a issue, a base e o worktree da entrega e inclui no diff as mudanças relevantes ainda sem commit.
Quando houver trabalho assíncrono, o revisor segue cancelamento, repetição e conclusão fora de ordem desde o consumidor (sem gerar falso positivo em variantes protegidas) e confere se fixtures, testes ou limiares foram relaxados para esconder falhas, distinguindo mudança aprovada, defeito comprovado, hipótese e lacuna de cobertura (validável com `.agents/skills/team-code-review/scripts/check_review_findings.py`).
O revisor devolve os achados à sessão de entrega sem editar o patch, publicar comentários ou substituir o aceite independente de `verify-pr`; a sessão de entrega verifica as conclusões, corrige o que estiver no escopo e roda novamente os testes afetados antes de devolver a entrega ou publicar o PR.
Você também pode chamar `/team-code-review` separadamente para revisar um diff, uma branch ou um PR. [Skill de revisão do time](../../.agents/skills/team-code-review/SKILL.md)

Em `verify-pr`, outra sessão recebe a issue e o PR, registra o cenário antes de ler a receita do autor quando separável, descobre e executa verificadores locais documentados dentro do escopo autorizado (ou segue o procedimento manual equivalente) sem herdar as premissas do autor, e compara o mesmo cenário na base comum e no head distinguindo o efeito do patch do risco de integração com a base avançada (com integração candidata isolada quando disponível).
Os pareceres possíveis são `PASS`, `PASS+NOTES`, `FAIL` e `INCONCLUSIVE`; lacunas essenciais geram `INCONCLUSIVE` e qualquer alteração de revisão invalida o parecer.
Para a fixture executável offline de relatórios A/B com referência independente, use `.agents/skills/verify-pr/scripts/verify_ab_reports.py` (com `tests/fixtures/verify-pr/ab_reports_fixture.py`).
O parecer distingue resultados reproduzidos pelo verificador daqueles informados pelo autor ou pela CI.

Em `verify-spec`, uma sessão limpa e independente lê os critérios da spec pai sem depender das evidências dos tickets, aceita uma revisão candidata ou a base final explicitamente identificada e executa as jornadas integradas de ponta a ponta (como o cenário de relatórios A/B, detectando entrega fixa de A ou de B mesmo com componentes isolados verdes e critérios omitidos do pai).
Cada critério é mapeado para jornada, revisão, dados, esperado, observado, veredito e lacunas, distinguindo explicitamente integração, aceite funcional e observação posterior (sem alterar implementação, publicar, reverter ou declarar produção validada).
Quando houver cobertura visual aplicável, a verificação combina o inventário aprovado validado por `check_frames.py` com inspeção visual independente além do `check_frames.py`.
Os pareceres possíveis são `PASS`, `PASS+NOTES` (sem bloqueio), `FAIL` reproduzível e `INCONCLUSIVE` com condição explícita de desbloqueio (por exemplo, referência ausente ou evidência de outra revisão).
Para o uso avulso offline no cenário integrado de relatórios A/B, rode `.agents/skills/verify-spec/scripts/verify_spec_journeys.py --spec-map tests/fixtures/prepare-issue/spec-complete.json --revision-kind final_base --evaluated-revision <sha> --variant correct`. [Skill de verificação de spec](../../.agents/skills/verify-spec/SKILL.md)

Em `deliver-spec`, o orquestrador lê uma issue pai/spec no GitHub e executa seus tickets abertos um por vez, respeitando as dependências declaradas.
Para cada ticket, ele mantém o estado da rodada e um dossiê compacto na sessão pai, delega a implementação para uma sessão filha limpa de `deliver-issue` (preservando o `team-code-review` interno) e delega a verificação para outra sessão filha independente de `verify-pr`.
Ao relançar a skill, o GitHub indica quais tickets já concluíram, quais têm PR aberto para verificar e quais ainda precisam de implementação (decisão mecânica reproduzível em modo somente leitura via `.agents/skills/deliver-spec/scripts/plan_next_action.py`, mantendo releitura ao vivo antes de qualquer efeito).
Um `FAIL` ou falha de CI após parecer positivo permite até duas correções no mesmo PR, cada uma seguida de nova verificação independente.
Ao pausar, a skill registra o motivo, as tentativas e o que destrava a retomada em um comentário no PR, na issue do ticket ou na spec pai quando não houver ticket aberto atribuível.
Quando o harness não suporta isolamento real para o verificador, o fluxo bloqueia o auto-merge e entrega o PR aberto para revisão humana.
Quando um PR aberto completa jornadas transversais da spec e a integração candidata pode ser exercitada, o orquestrador roda `verify-spec` em modo `candidate` em sessão isolada apenas para as jornadas afetadas (sem repetir todos os testes de cada PR): falha comprovada atribuível ao PR usa o orçamento de duas correções; incerteza bloqueante (`INCONCLUSIVE`, falta de isolamento ou falha não atribuível ao PR) pausa sem gastar tentativa.
Em `PASS` ou `PASS+NOTES` sem bloqueios e com CI verde, o orquestrador aciona o auto-merge respeitando a estratégia padrão e as proteções do repositório, aguarda a efetivação do merge, sincroniza a base local e limpa a branch e o worktree do ticket antes de iniciar o próximo.
Após o último merge e a sincronização da base, quando a spec possui jornadas transversais, o orquestrador valida a revisão exata de `final_base` em uma sessão isolada de `verify-spec` (revalidando qualquer evidência invalidada por avanço da base) e só declara aceite e executa a reflexão completa com evidência válida para todos os critérios do pai; para uma única issue sem jornada transversal, o fluxo proporcional é preservado.
Se a base final falhar, a skill reporta tickets integrados com aceite pendente, reprodução e próxima ação, e persiste a pausa na spec pai sem reabrir PRs, consumir tentativas de PRs encerrados ou reverter automaticamente (reflexão parcial só mediante pedido explícito).
O dossiê reúne modalidade da revisão (`independent_review`, `declared_self_review` ou `unavailable`), base e head, critérios, achados e destino, lacunas explícitas (inclusive em registros legados), limites aplicáveis, pareceres independentes, tentativas e atritos de CI ou ambiente por ticket, preservando o histórico entre mudanças de head e o escopo autorizado do par ticket/PR sem repetir entradas equivalentes nem publicar logs privados (validável com `.agents/skills/deliver-spec/scripts/check_dossier.py`).
Autorrevisão declarada nunca substitui `verify-pr` isolada: se faltar isolamento do verificador, o fluxo pausa antes do merge.
Ao concluir a spec, a skill agrupa as evidências do dossiê por classe de falha e revisão (considerando recorrência e impacto) e encaminha cada aprendizado comprovado para o mecanismo mais adequado (`api`, `type`, `lint`, `test`, `verifier`, `written_rule` ou `human_decision`), com justificativa, exemplo que falha, controle válido, destino separado (`project_rule`, `reusable_skill`, `structural_proposal` ou `human_decision`), prova da proteção e omissão de dados privados, sem inventar regras quando faltar evidência (reproduzível em modo somente leitura via `.agents/skills/deliver-spec/scripts/route_learnings.py`).
Mudanças estruturais além do escopo aprovado de regras permanecem como proposta mesmo com aplicação direta autorizada, e a etapa de análise nunca edita `brain/`, executa `correct`, altera código, cria commits ou abre PRs implicitamente.
Para refletir também em caso de pausa, peça "reflita mesmo se a rodada pausar" na chamada.
Para autorizar a aplicação sem uma confirmação adicional, peça "aplique diretamente as propostas de aprendizado" na mesma chamada (autorização independente da reflexão parcial).
Regras do projeto vão para um PR dedicado de `AGENTS.md`.
Melhorias reutilizáveis vão para um PR separado em `mswell/dotfiles`.
A skill sincroniza cópias locais compatíveis e preserva instalações via symlink.
A reflexão funciona da mesma forma com ou sem transcrições locais, pstack, `correct` ou Brainmaxxing instalados e sem exigir um vault `brain/`.
Para resumir de forma reproduzível e somente leitura as métricas de retrabalho (aceite inicial, inconclusivos, correções executadas separadas de reservas interrompidas, intervenção humana, reincidência, tempo e custo por aceite somente com unidades e dados suficientes) e o efeito posterior ao aceite (regressões associadas a jornadas e revisões com evidência, distinção entre ausência de acompanhamento e zero regressões, deduplicação em retomadas e taxa de escape apenas sobre janelas completas, sem acessar produção, coletar telemetria externa, disparar tarefas ou publicar por padrão), rode `.agents/skills/deliver-spec/scripts/summarize_metrics.py`.
No fechamento, o relatório reúne os perfis efetivos observados, cobertura de tokens e tempos, custos medidos e indicadores de qualidade.
Passe o histórico privado da rodada com `--profile-history history.jsonl` quando disponível.
O relatório é descritivo, e a avaliação de ganhos exige a comparação pareada da skill.
Os dois comandos de dossiê e métricas exibem uso local por etapa, com motivo para valores desconhecidos e cobertura por campo.
Desde a primeira entrega, mantenha o mapa opcional `local_usage` apenas nas entradas locais dos dois comandos, conforme o [exemplo da skill](../../.agents/skills/deliver-spec/SKILL.md#observe-stage-usage-locally).
O [roteiro de observação Codex](../../.agents/skills/deliver-spec/OBSERVATION.md) cobre o ensaio offline, a reconciliação autorizada com a origem e a limpeza seletiva.
Nunca copie as medições para o GitHub ou repasses entre agentes.
`deliver-issue`, `team-code-review`, `verify-pr` e `verify-spec` continuam independentes para uso avulso fora de `deliver-spec`. [Skill de entrega de spec](../../.agents/skills/deliver-spec/SKILL.md)

## Instalação interativa

Na raiz do projeto onde quer instalar as skills, rode o comando abaixo em um terminal com Node.js, npm e Bash.
Não precisa clonar o dotfiles antes.

```sh
npx github:mswell/dotfiles
```

O instalador abre o seletor do `npx skills` com as skills do time a partir do GitHub.
Depois, oferece nesta ordem o catálogo de Matt Pocock, as três skills do pstack de Poteto e o catálogo [Brainmaxxing](#skills-de-brainmaxxing).
Se recusar as três etapas, só o seletor das skills do time é aberto.
Cada etapa opcional aceita abre o próprio menu do CLI e instala a partir do repositório de origem.
[Instalador skills](https://github.com/vercel-labs/skills#install-a-skill)

Para usar as skills de um checkout local no lugar do catálogo do GitHub, rode o mesmo instalador pelo caminho do checkout:

```sh
bash ~/Projects/dotfiles/setup/install_team_skills.sh
```

1. Marque as skills do time com **Espaço** e confirme com **Enter**.
2. Escolha **Project** para instalar no projeto atual ou **Global** para usar em qualquer projeto.
3. No seletor de agentes, Codex e pi aparecem no grupo **Universal** e compartilham o diretório `.agents/skills`.
   Se escolher também um agente com destino separado, como Claude Code, escolha **Symlink (Recommended)** quando o CLI mostrar **Installation method**.
4. Confira os avisos de sobrescrita antes de confirmar.
5. Se aceitar uma etapa opcional, escolha o mesmo escopo e os mesmos agentes usados para o time.

Para instalar apenas o catálogo remoto do dotfiles (ou selecionar skills específicas como `verify-spec` sem instalar catálogos externos), rode:

```sh
npx skills@latest add mswell/dotfiles
npx skills@latest add mswell/dotfiles --skill verify-spec
```

Use `npx skills@latest update` para buscar novas versões das skills já instaladas pelo CLI e execute `add` novamente para selecionar novas skills.

## Skills de Matt Pocock

Abra o catálogo completo diretamente do repositório do Matt e marque as skills que quiser no seletor.
Para seguir o fluxo do time, selecione `grill-me`, `grilling`, `research`, `domain-modeling`, `prototype` e `wayfinder`.
Escolha o mesmo escopo usado para as skills do time.

```sh
npx skills@latest add mattpocock/skills
```

Se uma versão anterior já estiver instalada no destino, o resumo do CLI pode mostrar `overwrites`.
Confirme a substituição quando quiser que a versão desse destino venha do repositório do Matt.
Depois, `npx skills@latest update` acompanha a origem de cada instalação.

## Skills do pstack de Poteto

Instale as três skills a partir do catálogo oficial do pstack.
Escolha no menu o mesmo escopo e os mesmos agentes usados para as skills do time.

```sh
npx skills@latest add https://github.com/cursor/plugins/tree/main/pstack/skills \
  --skill how reflect correct
```

Use `how` para entender como uma parte do código funciona e `reflect` para tirar aprendizados de uma sessão.
Use `correct` quando um erro recorrente merecer uma mudança no código, num teste ou numa regra automatizada.
Confira no resumo se alguma das três já existe e será substituída. [Catálogo oficial do pstack](https://github.com/cursor/plugins/tree/main/pstack/skills)

## Skills de Brainmaxxing

Aceite a última etapa opcional para abrir o catálogo [Brainmaxxing de Poteto](https://github.com/poteto/brainmaxxing), ou abra o seletor diretamente:

```sh
npx skills@latest add poteto/brainmaxxing
```

Escolha as skills, o mesmo escopo e os mesmos agentes usados para as skills do time.
Os catálogos de pstack e Brainmaxxing oferecem `reflect`.
Se selecionar as duas versões para o mesmo destino, confira os avisos de sobrescrita antes de confirmar.

## Links diretos ou cópias a partir de um checkout

Clone o dotfiles em um caminho estável, como `~/Projects/dotfiles`.
Rode o instalador a partir do projeto consumidor ou use `--global` para disponibilizar as skills em qualquer projeto.
Use `--copy` para copiar as skills selecionadas (incluindo `scripts/`) sem criar links para o checkout, preservando sempre alterações locais existentes.

```sh
python3 ~/Projects/dotfiles/setup/install_team_skills.py --list
python3 ~/Projects/dotfiles/setup/install_team_skills.py --skill deliver-issue --skill deliver-spec --skill team-code-review --skill verify-pr --skill verify-spec
python3 ~/Projects/dotfiles/setup/install_team_skills.py --copy --skill verify-spec
python3 ~/Projects/dotfiles/setup/install_team_skills.py --global
```

Por padrão, o instalador cria links relativos na pasta `.agents/skills/` do projeto atual, que Codex e pi compartilham.
Com `--copy`, ele copia as skills selecionadas (excluindo caches Python) para `.agents/skills/` sem sobrescrever arquivos ou pastas já existentes.
Com `--global`, ele instala em `~/.agents/skills/` e aponta as entradas do pi para essas mesmas skills.
O pi usa `~/.pi/agent/skills/` ou a pasta de skills de `PI_CODING_AGENT_DIR`, se estiver configurada.
Sem `--skill`, o instalador seleciona todo o catálogo deste checkout (as 6 skills do time e seus auxiliares em `scripts/`).
Para usar as skills externas (todas opcionais), siga os passos de [Matt Pocock](#skills-de-matt-pocock), [pstack de Poteto](#skills-do-pstack-de-poteto) e [Brainmaxxing](#skills-de-brainmaxxing).

Se já houver uma cópia ou um link para outro destino, compare os arquivos e mova a instalação anterior para fora das pastas de descoberta antes de tentar novamente.
Para atualizar uma skill, atualize o checkout do dotfiles e abra uma nova sessão de Codex ou use `/reload` no pi.
Rode o instalador de novo para incluir skills novas.
Cada link depende do caminho do checkout na máquina. Para distribuir arquivos versionados junto com o projeto consumidor, use o procedimento abaixo.

## Versionar as skills em outro projeto

Este checkout já fornece as skills em [`.agents/skills/`](../../.agents/skills).
Codex e pi descobrem essa pasta a partir de um projeto confiável.
Abra uma nova sessão de Codex ou use `/reload` no pi após atualizar os arquivos.
Se uma instalação pessoal anunciar o mesmo nome, confira se o caminho selecionado aponta para a pasta do projeto.

Para adotar o fluxo em outro repositório, copie a pasta a partir da revisão de dotfiles escolhida pelo time e versione a cópia no projeto consumidor.
O exemplo abaixo é executado na raiz do projeto consumidor, com `dotfiles` em um diretório irmão.
Confira a simulação antes de aplicar, sobretudo se o destino já contiver skills com os mesmos nomes.

```sh
mkdir -p .agents/skills
rsync -ani ../dotfiles/.agents/skills/ .agents/skills/
rsync -ai ../dotfiles/.agents/skills/ .agents/skills/
```

Nas instruções do projeto consumidor, indique o tracker e o glossário adotados.
Para usar Wayfinder com GitHub, indique a seção “Wayfinding operations” deste guia nas instruções do projeto.
Nas skills do Matt, uma chamada à ferramenta “Skill” significa carregar o `SKILL.md` da skill nomeada com o mecanismo disponível no agente.
Em um harness sem subagentes, a entrega pode usar uma sessão local nova quando o harness oferecer esse recurso.
Quando só houver revisão na sessão atual, a devolutiva informa essa limitação.

## Wayfinding operations

Use uma issue com a label `wayfinder:map` para registrar o objetivo e o índice de decisões.
Cada decisão vira uma sub-issue com a label `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling` ou `wayfinder:task`.
Quando o tracker não oferece sub-issues, use uma lista de tarefas no mapa e inclua o link do mapa em cada decisão.
Registre os bloqueios como dependências entre issues ou, se o tracker não oferecer esse recurso, como links para as decisões que precisam ser resolvidas antes.

Para retomar o trabalho, escolha uma decisão aberta, sem responsável e com todos os bloqueios resolvidos.
Atribua a decisão ao engenheiro responsável, registre a resposta na issue e feche-a.
Acrescente ao mapa o título com link e uma frase com a decisão tomada.
Use `prepare-issue` quando for hora de transformar a decisão em trabalho de implementação.

## Validação ponta a ponta e limites do ensaio

Para reproduzir localmente a instalação limpa e o fluxo completo de relatórios A/B sem publicar PRs reais no GitHub, execute:

```sh
python3 tests/test_install_team_skills.py
python3 tests/test_team_skills_e2e.py
```

O ensaio distingue explicitamente o que cada verificação comprova:

- **Automatizado:** instalação limpa seletiva e completa (symlinks e `--copy`), preservação de alterações locais em conflito, ausência de fallback para o checkout original, validação de links e âncoras relativas nos guias instalados e execução offline dos 10 scripts auxiliares (`check_journey_map.py`, `check_repro_brief.py`, `check_review_findings.py`, `verify_ab_reports.py`, `check_frames.py`, `check_dossier.py`, `plan_next_action.py`, `route_learnings.py`, `summarize_metrics.py`, `verify_spec_journeys.py`) no cenário de relatórios A/B.
- **Simulado:** estado do GitHub (spec pai, tickets, PRs abertos, retomada, mudança de head, status de CI, auto-merge e comentários de pausa) em memória, sem abrir, comentar ou fazer merge de PRs reais, além da chamada ao `npx skills` no instalador interativo via stub local.
- **Dependente de um harness real:** isolamento efetivo de sessões filhas/subagentes (`deliver-issue`, `team-code-review`, `verify-pr`, `verify-spec`), execução ao vivo da API do GitHub e das proteções de branch/CI, download remoto pelo `npx skills@latest` e inspeção visual em navegador real além do `check_frames.py`.

## Origem e atualização

`prepare-issue`, `deliver-issue`, `deliver-spec`, `team-code-review`, `verify-pr` e `verify-spec` são mantidas pelo time.
As referências de desenho são o [planejamento de Addy Osmani](https://github.com/addyosmani/agent-skills/tree/main/skills/planning-and-task-breakdown), a [implementação de Matt Pocock](https://github.com/mattpocock/skills/blob/5beb35b040e3de97e54fa9e386d7e42d15c295c2/skills/engineering/implement/SKILL.md) e a [verificação pré-merge de Lauren Tan](https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/playbooks/shipping.md).
As skills do time têm instruções próprias e funcionam sem instalar esses pacotes.

## Referências da revisão opcional

- **Matt Pocock, `code-review`.** Compara o diff com a especificação e com os padrões documentados do projeto em duas leituras independentes. O time aproveita as duas perguntas na revisão local. [Skill do Matt](https://github.com/mattpocock/skills/blob/abeeaf95660ba9e8b7c753eb38f441ca707a8823/skills/engineering/code-review/SKILL.md)
- **Addy Osmani, `code-review-and-quality`.** Revisa correção, legibilidade e simplicidade, arquitetura, segurança e desempenho. O time aproveita a checagem de quem chama o código, dos testes e da versão anterior antes de atribuir uma regressão ao diff. [Skill do Addy](https://github.com/addyosmani/agent-skills/blob/8c99fa36d90068c82d547f7c12a9d67a3e95f4ee/skills/code-review-and-quality/SKILL.md)
- **Lauren Tan, `interrogate` no pstack.** Os revisores investigam hipóteses e o coordenador repete os casos antes de consolidar o relato. O time aproveita a descrição da condição, do resultado observado e do esperado quando um teste focado esclarece o achado. [Skill do pstack](https://github.com/cursor/plugins/blob/7a583913eb1b8d1a0ee76753d1a2cf072e7b54f9/pstack/skills/interrogate/SKILL.md)
