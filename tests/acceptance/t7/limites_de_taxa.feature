# language: pt
@t7
Funcionalidade: Limites de taxa por host e por provedor
  Para não sobrecarregar sites de empresas nem estourar a cota dos provedores
  Como operador responsável
  Quero uma requisição por host por vez e um ritmo máximo por provedor

  Contexto:
    Dado o relógio controlado pelo teste

  @R19
  Cenário: uma requisição simultânea por host
    Quando 3 tarefas pedem passagem para o host "exemplo.example" ao mesmo tempo
    Então no máximo 1 tarefa esteve dentro do limite do host "exemplo.example" por vez
    E as 3 tarefas passaram, uma depois da outra

  @R19
  Cenário: hosts diferentes não se bloqueiam
    Quando 1 tarefa ocupa o host "exemplo.example"
    E outra tarefa pede passagem para o host "outro.example"
    Então a tarefa de "outro.example" passa sem esperar

  @R19
  Cenário: o host é comparado sem diferença de maiúsculas nem ponto final
    Quando 1 tarefa ocupa o host "Exemplo.Example."
    E outra tarefa pede passagem para o host "exemplo.example"
    Então a segunda tarefa espera a primeira sair

  @R19
  Cenário: a passagem é devolvida mesmo quando a tarefa falha ou é cancelada
    Dado 1 tarefa que ocupa o host "exemplo.example" e termina com erro
    Quando outra tarefa pede passagem para o host "exemplo.example"
    Então a tarefa passa sem esperar

  @R19
  Cenário: hosts ociosos são esquecidos para a memória não crescer sem limite
    Dado um limitador configurado para guardar no máximo 100 hosts
    Quando 1000 hosts distintos são usados e liberados, um depois do outro
    Então o limitador guarda no máximo 100 hosts

  @R20
  Cenário: o provedor respeita o ritmo configurado
    Dado o provedor "fake-search" limitado a 2 requisições por segundo, com rajada de 2 e 10 simultâneas
    Quando 6 tarefas pedem passagem para o provedor "fake-search" no mesmo instante
    Então 2 passam imediatamente
    E as outras 4 passam ao longo dos 2 segundos seguintes do relógio
    E nenhuma espera usou tempo real

  @R20
  Cenário: o provedor respeita o máximo de chamadas simultâneas
    Dado o provedor "fake-verifier" limitado a 100 requisições por segundo, com rajada de 100 e 2 simultâneas
    Quando 5 tarefas pedem passagem para o provedor "fake-verifier" e ficam dentro do limite
    Então no máximo 2 tarefas estiveram dentro do limite ao mesmo tempo

  @R20
  Cenário: depois de um 429 o provedor fica em silêncio pelo tempo pedido
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 30 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa só passa depois de 30 segundos do relógio

  @R20
  Cenário: provedor sem limite configurado usa o padrão conservador
    Quando 3 tarefas pedem passagem para o provedor "provedor-desconhecido" no mesmo instante
    Então 1 passa imediatamente
    E as outras 2 passam uma por segundo do relógio

  @R20
  Cenário: adiamento abusivo é limitado
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 86400 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa passa depois de no máximo RETRY_AFTER_MAX_SECONDS segundos do relógio

  @R20
  Cenário: adiamento menor não encurta um adiamento maior já pedido
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 30 segundos
    E o provedor "fake-search" é adiado por 5 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa só passa depois de 30 segundos do relógio

  @R25
  Cenário: uma tarefa por vez em cada chave exclusiva
    Quando 3 tarefas pedem exclusividade para a chave "crawl:d1" ao mesmo tempo
    Então no máximo 1 tarefa esteve dentro da chave "crawl:d1" por vez
    E as 3 tarefas passaram, uma depois da outra

  @R25
  Cenário: chaves diferentes não se bloqueiam
    Quando 1 tarefa ocupa a chave "verify:EMAIL:aaa"
    E outra tarefa pede exclusividade para a chave "verify:EMAIL:bbb"
    Então a tarefa de "verify:EMAIL:bbb" passa sem esperar

  @R25
  Cenário: a exclusividade é devolvida mesmo quando a tarefa falha ou é cancelada
    Dado 1 tarefa que ocupa a chave "dns:d1" e termina com erro
    Quando outra tarefa pede exclusividade para a chave "dns:d1"
    Então a tarefa passa sem esperar

  @R25
  Cenário: chaves ociosas são esquecidas para a memória não crescer sem limite
    Quando 1000 chaves exclusivas distintas são usadas e liberadas, uma depois da outra
    Então o limitador não guarda nenhuma chave exclusiva
