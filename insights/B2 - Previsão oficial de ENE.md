---
tags: [plano-pos-auditoria, baseline-externo, ons, pdo, dessem, sintegre]
data: 2026-10-15
tarefa: B2 (resolve C5 e a pergunta 62 da auditoria)
---
# B2: existe uma previsão oficial de ENE melhor que a nossa proxy?

> Plano: [Plano de ação pós-auditoria](https://claude.ai/code/artifact/c753883a-a1e1-4cd8-b9f2-42954ec53960). Critério: (a) o número oficial vira o baseline B2, ou (b) a inacessibilidade fica registrada com evidência e a proxy fica formalmente justificada.

## Resultado: (b), com a proxy reforçada
1. **O número oficial não é dado aberto.** A NT-ONS DOP 0022/2025 (§6.1) diz que a restrição energética é "prevista na etapa de programação diária, com definição dos valores previstos de restrição por submercado e por fonte". Esse detalhamento sai no PDO/RDE, publicado no **SINtegre**, que exige login. Evidência (15/10/2026): `https://sintegre.ons.org.br/` responde 302 para `/_layouts/15/Authenticate.aspx`, com cadastro próprio ("Cadastre-se").
2. **Nenhum dos 98 conjuntos do bucket público do ONS traz a restrição prevista.** Os candidatos foram verificados:
   - `programacao_diaria` (PDO por usina): para eólica e solar, só a geração programada; as colunas de decomposição (ordem de mérito, razão elétrica, inflexibilidade) são zero;
   - `balanco_dessem_geral` / `balanco_dessem_detalhe`: geração por fonte e subsistema da rodada do DESSEM, antes do fechamento;
   - `programacao_fluxo_controlado`: fluxos dos elos controláveis (útil para a F2, não para a B2).
3. **A nossa proxy já usa o programa final do ONS (pergunta 62 respondida).** Em 14 dias de 2025–2026, na EOL NE, o `val_programado` do arquivo previsão × programado coincide com o PDO final: razão mediana de 0,993 (faixa 0,953–1,002; a diferença vem do mapeamento de usinas). A saída bruta do DESSEM difere mais (0,893–1,079). Ou seja, o `val_programado` é **posterior** ao Pós-DESSEM e ao fechamento do balanço, e a proxy "previsão − programado" é a versão pública mais completa do corte que o ONS decide na véspera.
4. **O que o número oficial teria a mais:** a separação do corte programado por motivo (energético contra elétrico). A nossa proxy mistura os dois, o que explica parte da inclinação de 0,54 contra o ENE realizado.
5. **Na UFV, a comparação não fecha** (razão mediana de 0,84, faixa 0,46–1,09): o universo de usinas solares do PDO, do arquivo previsão × programado e do nosso mapeamento são diferentes. Isso entra na **B3**.

## Sinal anterior que apareceu de brinde
O balanço do DESSEM sai **mais cedo** que o arquivo previsão × programado (Last-Modified entre 13h30 e 16h de D−1, contra 18h–21h). Ele é menos preciso que o programa final, mas pode servir de reserva quando o arquivo final atrasar (modo degradado da esteira, P3).

## Pendência opcional (depende da usuária)
Criar uma conta no SINtegre e verificar se o RDE/PDO com a restrição prevista por motivo fica visível para um perfil que não é agente. Se ficar, ele vira o baseline B2 e a H5 é refeita contra ele na janela prospectiva.

## Reprodução
Comparação em `data_clean/eda/b2_programado_pdo_dessem.csv` (14 dias, EOL e UFV NE).

## Adendo (15/10/2026): o RDE do SINtegre foi verificado
A usuária criou uma conta no SINtegre (perfil não agente) e baixou dois RDE para `data_raw/sintegre/` (fora do git): 18/01/2026 (`.doc`) e 23/08/2026 (`.pdf`).
- **O RDE não traz número de restrição prevista de eólica ou solar.** É um documento **qualitativo** de diretrizes: política de transferência entre submercados, ordem de redução de geração (hidro sem vertimento → térmica fora da ordem de mérito → hidro com vertimento → eólica/solar proporcional à disponibilidade, a mesma da NT 0022), prioridades de uso dos recursos em tempo real e tabelas de CVU das térmicas.
- **O que ele tem de útil é um sinal categórico.** Nos dias com excedente esperado, aparece a seção "Diretrizes específicas para os períodos de carga mínima": acionamento ou não do **Plano de Gestão de Excedentes** (Tipo III) e listas de usinas hidrelétricas e térmicas passíveis de desligamento. Em 23/08/2026 a seção existe e diz "Haverá acionamento"; em 18/01/2026 a seção não existe.
- **Horário:** o RDE de 18/01/2026 foi salvo às 20h57 de 17/01 (metadados do arquivo), ou seja, sai na noite de D−1, dentro do prazo de emissão.
- **Histórico:** a usuária viu lacunas (setembro/2026 só tem os dias 1–5 e 26–30; julho incompleto; agosto completo). Uma série diária confiável não é viável.

**Conclusão da B2:** os "valores previstos de restrição por submercado e por fonte" citados na NT 0022 ficam embutidos na geração programada do PDP, que é exatamente o `val_programado` que já usamos. Não existe, nem no SINtegre, um baseline numérico melhor que a proxy B0. **A B2 fecha no desfecho (b)**, agora com verificação direta.
**Uso secundário:** o sinal "acionamento do Plano de Gestão de Excedentes" entra como candidato para a **M6** (dias Tipo III). Como o histórico tem lacunas, ele serve para marcar os dias, não como feature contínua.
