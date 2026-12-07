# Quando usar retro no fluxo do time

Para melhorar a próxima sessão de quem implementa, comece com a `retro` do Matt Pocock.
Ela lê a sessão indicada, usa a atual por padrão e recomenda melhorias no ambiente do agente, como um teste automatizado, uma pista de navegação ou a retirada de uma instrução redundante.
Passe os links dos pareceres que a sessão deve considerar. [Matt Pocock, retro](https://github.com/mattpocock/skills/blob/abeeaf95660ba9e8b7c753eb38f441ca707a8823/skills/engineering/retro/SKILL.md)

Para revisar as próprias skills, a `reflect` de Lauren Tan extrai correções e falhas recorrentes da conversa ativa, lê as skills envolvidas e pede aprovação antes de editá-las.
Uma melhoria que pode ser automatizada vai para o backlog. [Lauren Tan, reflect](https://github.com/cursor/plugins/blob/7a583913eb1b8d1a0ee76753d1a2cf072e7b54f9/pstack/skills/reflect/SKILL.md)

Quando o mesmo erro já apareceu em mais de uma ocasião, a skill irmã `correct` consulta também comentários de revisão e testa a prevenção contra um caso anterior. [Lauren Tan, correct](https://github.com/cursor/plugins/blob/7a583913eb1b8d1a0ee76753d1a2cf072e7b54f9/pstack/skills/correct/SKILL.md)

No catálogo consultado de Addy Osmani, a prática mais próxima para um bug é o teste de regressão em `debugging-and-error-recovery`.
A coleção reúne também técnicas de contexto, documentação e entrega. [Catálogo de skills](https://github.com/addyosmani/agent-skills/tree/8c99fa36d90068c82d547f7c12a9d67a3e95f4ee/skills) · [Depuração e teste de regressão](https://github.com/addyosmani/agent-skills/blob/8c99fa36d90068c82d547f7c12a9d67a3e95f4ee/skills/debugging-and-error-recovery/SKILL.md)

## Piloto opcional depois do merge

Em uma sessão separada, indique os PRs de uma entrega ou de um período.
Use os pareceres de `verify-pr`, os checks e as issues vinculadas como evidência.
Se uma revisão local feita com `team-code-review` contiver contexto importante, indique também a sessão ou leve o trecho relevante para a retro.
Leia as observações do parecer mesmo quando o título registrar apenas `PASS`.

Para cada sinal relevante, confira o estado atual, agrupe duplicatas e indique se o time já o resolveu, se há uma ação pendente ou se vale experimentar uma mudança de processo.
Inclua o link de origem e como conferir o resultado de cada proposta.
Apresente as propostas ao time antes de abrir uma issue ou alterar uma skill.

No PR #369, a nota sobre o falso verde já apontava para a #370.
A #370 foi encerrada pelo #371 e, em 23 de novembro de 2026, a investigação na #372 também constava como encerrada pelo #374.
A lição reutilizável é verificar, com uma entrada inválida, se o CI realmente propaga a falha de um comando cuja saída é processada.
Nesse caso, o teste já foi entregue e a retro pode registrar a evidência de que o aprendizado foi aplicado. [Parecer do #369](https://github.com/bVtron/ASM-SSC/pull/369#issuecomment-6974829732) · [PR #371](https://github.com/bVtron/ASM-SSC/pull/371) · [Issue #372](https://github.com/bVtron/ASM-SSC/issues/372)
