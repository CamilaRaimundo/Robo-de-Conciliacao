# Guia de estudo do Robô de Conciliação

Este projeto conversa direto com o seu trabalho na Lecom: robô, fila, falha de
sistema e cliente perguntando "o robô rodou?". A diferença é que aqui você pode
mostrar o código e explicar cada decisão.

## As ideias centrais, em palavras simples

**Fila de itens com estado.** O robô não processa "uma planilha". Ele processa
itens, e cada item tem um estado: pendente, processando, feito, erro de negócio
ou erro de sistema. Se o robô cair no meio, ele volta e continua de onde parou,
sem refazer o que já foi feito. É o que o Orchestrator do UiPath chama de Queue.

**Erro de negócio x erro de sistema.** A pergunta mais comum de entrevista de RPA.
- Negócio: o dado está errado (valor diferente do boleto). Tentar de novo dá o
  mesmo erro, então vai para uma pessoa.
- Sistema: o portal caiu, demorou, recusou por excesso de chamadas. Tentar de
  novo mais tarde resolve.

**REFramework.** O modelo de robô do UiPath em quatro estados: Init (prepara),
Get Transaction (pega o próximo item), Process (trabalha nele) e End (fecha). O
`robo.py` segue esse desenho.

**Idempotência.** Fazer duas vezes dá o mesmo resultado que fazer uma. O robô
manda o id do item como chave; se ele cair depois de o portal dar a baixa, a
nova tentativa recebe o mesmo recibo em vez de baixar duas vezes.

**HTTP 200 com erro.** Sistema antigo responde "200 OK" com `"status": "erro"`
no corpo. Robô que só olha o código acha que deu certo. Este olha o corpo.

**Conciliação.** No fim, o robô confere com o sistema: o que eu marquei como
feito está mesmo lá? É a diferença entre "o robô rodou" e "o trabalho foi feito".

**Trava.** Dois robôs na mesma fila ao mesmo tempo podem dar baixa duplicada. A
trava é um arquivo que só um processo consegue criar.

## Perguntas de entrevista, com a resposta

**"Como você trata exceção num robô?"** Separo negócio de sistema. Negócio vai
para fila de tratamento manual com o motivo; sistema volta para a fila com
espera crescente, até três tentativas. Se cinco itens seguidos falham por
sistema, paro o robô: o sistema caiu, e insistir só gasta a fila.

**"Como garante que não duplica?"** Carga idempotente, reserva atômica,
chave de idempotência por item, trava contra execução dupla e conciliação no fim.

**"Como sabe que o robô rodou?"** Métrica por execução com o carimbo do último
sucesso, e alerta quando passa do prazo. Alerta de "não rodou", não só de "deu
erro".

**"Por que não fez com UiPath?"** O conceito é o mesmo, e em Python dá para
testar cada parte automaticamente. Robô de tela teria seletor estável e espera
por elemento; a fila, os estados e a conciliação seriam iguais.

## Exercícios

1. Rode `demonstrar --instabilidade 0.4` e veja quantas execuções o robô
   precisa.
2. Acrescente um erro de negócio novo no portal (boleto vencido) e um teste.
3. Mude `MAX_FALHAS_SEGUIDAS` para 2 e rode o teste do portal fora.
