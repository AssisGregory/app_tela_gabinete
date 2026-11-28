# Regras do Projeto e Economia de Contexto

## Objetivo
Reescrever o app local de monitoramento de tela do gabinete a partir da engenharia reversa controlada do alvo em `../app-original`.

## Regras Estritas de Execução
1. Nunca leia arquivos inteiros grandes ou dumps brutos. Use as ferramentas do MCP `rea` com consultas direcionadas (símbolos, strings, entrypoints, fluxos específicos).
2. Trabalhe em 3 fases separadas:
   - Fase 1 (Descoberta): Mapear stack, arquitetura, comunicação USB/Serial/HID com a telinha e fontes de sensores. Salvar resumo em `docs/01-arquitetura.md`.
   - Fase 2 (Contrato e Regras): Documentar protocolo de envio de frames/dados para a tela, estados da UI e layout em `docs/02-spec.md`.
   - Fase 3 (Implementação): Escrever código novo apenas com base nos arquivos de `docs/`.
3. Saídas curtas: Ao investigar, retorne apenas evidências objetivas, assinaturas e regras de negócio. Não cole blocos longos de código descompilado no chat.
4. Escopo mínimo: Implemente um fluxo vertical funcional por vez.
