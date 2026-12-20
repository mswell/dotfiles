# Do tmux ao Rex no Mac

[English](rex-en.md) · [Instalação, conflitos, temas e Neovim](../README.md#rex-opcional-no-macos)

Na raiz dos dotfiles, execute `bash install.sh --rex preview`, confira o destino e use `bash install.sh --rex install`.
Se já houver um perfil pessoal, compare os arquivos antes de escolher `replace`.
Confira com `rex config check` e recarregue a configuração pela paleta do Rex.
A instalação isolada copia só o Lua.
Mantenha os arquivos Zsh dos dotfiles atualizados para integrar tema e seletor.

## Primeiro projeto

Pressione `Ctrl+a`, solte e digite a tecla da tabela.
Maiúsculas usam Shift.

| Tecla | Resultado |
| --- | --- |
| `f` | Busque a worktree por FZF, confirme com Enter, confira o caminho completo e confirme de novo. |
| `s` | Alterne entre sessões abertas. |
| `A`, `P`, `C` | Abra Pi, Pi com nome solicitado ou Codex na pasta do processo em primeiro plano. |
| `c`, `1` a `9`, `n`, `,` | Crie, escolha pela posição na barra lateral do cliente, avance ou renomeie uma aba. |
| `\|`, `-`, `z` | Divida à direita, abaixo ou alterne o zoom. |
| `h j k l`, `H J K L` | Mude o foco ou mova o divisor em 5% da divisão. |
| `Ctrl+r` | Repita o redimensionamento com as direções até Esc ou Enter. |
| `Ctrl+a`, `r` | Envie Ctrl+a ao programa ou recarregue o perfil. |
| Esc | Navegue com hjkl, selecione com v, copie com y ou Enter e cancele com Esc. |
| `p` | Cole da área de transferência do Mac. |
| Espaço, `i`, `u` | Abra o terminal flutuante, consulte cht.sh ou escolha uma URL do histórico. |

No Zsh local interativo, `Ctrl+f` também abre a busca.
No tmux aninhado, o Zsh mantém o seletor do tmux.
Preserve o nome gerado para retomar a mesma sessão mesmo depois de mudar de pasta.
Aguarde o prompt e confira `pwd -P` antes de abrir agentes.
O Rex pode ainda desconhecer a pasta durante a inicialização.
Disponibilize `pi` e `codex` em `~/.local/bin` ou no PATH do servidor.
Os atalhos A, P e C mantêm o foco na origem.
Selecione a nova aba pelo nome para usar o agente.

## Ensaio reproduzível

Ambiente observado em dezembro de 2026 com macOS 27.2.1, Rex 1.0.1 API 31, Python 3.14.6, Git 2.54, FZF 0.75, Zsh 5.9, tmux 3.8 e Neovim 0.12.7.
Execute na raiz e confira se algum requisito ausente causou um teste ignorado.

```sh
bash tests/test_rex_install.sh
python3 -B -m unittest discover -s tests -p 'test_rex*.py' -v
bash tests/test_rex_theme.sh
zsh -f tests/test_zsh_sessionizer.zsh
nvim --clean -i NONE -n -l tests/test_rex_nvim.lua
```

`Migration.test_migration` instalou em HOME temporário, selecionou uma worktree Git externa com espaço e abriu um Pi simulado no caminho confirmado pelo shell.
Logo após a abertura, o teste conferiu a aba ativa e o painel de origem no servidor sem reposicionar o foco.
Com o perfil de `bb9d267`, a aba ativa mudou e a verificação falhou.
Com a [correção do PR #136](https://github.com/mswell/dotfiles/pull/136), os 16 testes Python do Rex passaram sem exceções ou casos ignorados.
O servidor era local e descartável, com diálogos e seleção do cliente simulados.
No mesmo perfil, o teste conferiu os códigos de fundo Day e Night emitidos pelo Zsh com pkill inerte, iniciou tmux privado, reverteu o Lua e leu `back-in-tmux` com o prefixo pessoal preservado.
Os demais testes cobrem conflitos, restauração do original, homônimos, cancelamento, agente ausente, foco, atalhos e consultas com substitutos.

## Verificação guiada do foco

Use uma conta descartável no Mac, com o Rex aberto, FZF instalado e sem perfil existente.
Execute da raiz em outro terminal visível ao lado do Rex.
A recarga altera todas as sessões dessa conta.
O script cria substitutos locais para Pi, Codex, curl e open, sem habilitar controle remoto.
O exemplo cria um link temporário e só o remove se ainda apontar para o perfil de teste.

```sh
(
  set -e
  fixture=$(python3 tests/verify_rex_focus.py)
  profile="$HOME/.config/rex/init.lua"
  mkdir -p "$HOME/.config/rex"
  test ! -e "$profile" && test ! -L "$profile" || exit 1
  ln -s "$fixture/init.lua" "$profile"
  trap 'if [ "$(readlink "$profile")" = "$fixture/init.lua" ]; then unlink "$profile" && rex config reload; fi' EXIT
  python3 tests/verify_rex_focus.py "$fixture"
)
```

Selecione a aba `from…` indicada, pressione Ctrl+f, busque o nome `to…` exibido e confirme duas vezes.
Siga os passos impressos sem clicar ou corrigir o foco até a seleção explícita de Codex.
Digite 1 e Enter no destino, consulte golang/map, espere RESULT, pressione Enter para fechar e digite 2 e Enter.
Após cada abertura com A, P e C, use Ctrl+a u e confirme a única URL da origem.
Somente ao selecionar Codex a URL deve ser a dele.
O verificador compara os eventos na ordem, falha após 120 segundos sem avanço e encerra as duas sessões que criou.
O ensaio gráfico requer digitação no cliente e fica fora da suíte automática, que testa o verificador com sequências válidas e incorretas.

## O que conferir no cliente

Use uma conta descartável com o mesmo perfil.
Para reproduzir sem agentes ou rede, restrinja o PATH da busca de agentes no Lua a uma pasta temporária com substitutos de pi e codex que imprimam `pwd -P` e executem `/bin/cat`.
Na cópia de teste, troque também os caminhos absolutos de curl e open por scripts locais que registrem os argumentos e imprimam uma resposta sintética.
Confira os três ajustes antes de recarregar.
A prova gráfica da #123 abriu a sessão diretamente na worktree com `rex new`.

- Com um leitor em modo raw exibindo uma URL HTTP de teste, “ação” e “café” em linhas separadas, use `Ctrl+a Esc` e `k k v j l l h l l y`.
  A área de transferência continha as duas últimas linhas e `Ctrl+a p` entregou ambas com acentos.
  O prefixo duplicado enviou o byte 01.
- `Ctrl+a A` abriu o substituto na worktree e manteve a origem visível no Mac.
  Na verificação gráfica do PR #136, logo após A, P e C, `Ctrl+a u` ofereceu apenas a URL da origem.
  Após selecionar Codex, o seletor ofereceu apenas a URL do Codex.
  Com várias sessões, `Ctrl+a 2` selecionou a segunda aba global, em outra sessão.
  O tmux numera janelas por sessão e redimensiona em cinco células.
- `Ctrl+a u` passou só a URL escolhida ao substituto.
  Em `Ctrl+a i`, golang e map produziram `https://cht.sh/golang/map` e Enter devolveu o foco.
  Sem substitutos, o texto da consulta vai ao serviço e o link escolhido abre no navegador.
- O mapa instalado não apresentou diagnósticos ou sequências duplicadas no mesmo modo.
  Em cada Mac, confira possíveis conflitos do sistema e das preferências locais.
  Para testar a repetição, divida à direita, entre com `Ctrl+a Ctrl+r`, pressione h duas vezes e saia com Esc.
  Confira a digitação no painel e repita com Enter.
  A cobertura gráfica de todas as sequências e saídas continua pendente.
- No protocolo legado, Shift, Ctrl e Alt com Enter geraram respectivamente `ESC [27;2;13~`, `ESC [27;5;13~` e `ESC CR`.
  Com Kitty ativo, a [prova anterior](https://github.com/mswell/dotfiles/pull/128) registrou `ESC [13;2u`, `ESC [13;5u` e `ESC [13;3u`.
  O efeito depende do programa e não foi confirmado em agentes reais neste ensaio.
- O tmux destes dotfiles usa histórico de 10.000 linhas e alertas visuais de atividade.
  O Rex fornece texto do painel e o seletor oferece até 2.000 URLs distintas.
  A [prova de histórico](https://github.com/mswell/dotfiles/pull/132) recuperou um link após 100 linhas.
  A barra lateral mostrou estados nativos de trabalho e conclusão.
  A [troca visual](https://github.com/mswell/dotfiles/pull/133) alterou texto, fundo e cabeçalho.
  A capacidade total e a equivalência dos alertas continuam pendentes.

## Persistência e retorno

| Cenário | Layout | Diretórios | Processo |
| --- | --- | --- | --- |
| Novas conexões da CLI ao servidor vivo | Mesmos IDs das duas abas | Mesma worktree | Mesmo PID de cat |
| Reiniciar só o servidor descartável com `--restore=true` | Mesmos IDs e divisão horizontal 50/50 | Ambas as pastas preservadas | Dois novos Zsh substituíram os dois cat |
| Desconectar e reconectar o cliente gráfico | Pendente | Pendente | Pendente |
| Reiniciar o aplicativo | Pendente | Pendente | Pendente |
| Reiniciar o macOS | Pendente | Pendente | Pendente |

Para comparar em uma janela de manutenção, registre `rex session inspect ID --json` e `rex block call -b BLOCO process` antes e depois de cada cenário com um processo de teste identificado.
Confira também se o servidor continuou vivo e se o processo responde mantendo o estado anterior.
Voltar a uma aba não comprova reconexão.
O teste de servidor usou `rex server run` com HOME, `--listen` e `--state-dir` privados, dois painéis com `/bin/cat` em pastas diferentes e SIGTERM apenas no servidor de teste.
Ao iniciar outro servidor com o mesmo estado, os PIDs mudaram.
O aplicativo e o Mac permaneceram ligados.

Para voltar, salve o trabalho e execute `bash install.sh --rex rollback` com o mesmo destino.
Confira o original restaurado ou a remoção do arquivo e guarde eventuais edições salvas em `rex-edits-*`.
Recarregue o perfil pela paleta, abra um novo shell fora do Rex e execute `tmux new-session -A -s trabalho`.
A reversão isolada preserva o tmux e não desfaz uma instalação completa nem transfere processos.
