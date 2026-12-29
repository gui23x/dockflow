
https://github.com/user-attachments/assets/a7265f42-be8f-4fa2-a6fb-693e1529d3eb

# dockflow

Utilitário open source para macOS que utiliza as laterais livres do Dock para acesso rápido a arquivos, capturas recentes, downloads e notas, desenvolvido em Python com bindings nativos via PyObjC (AppKit, Quartz e QuickLook).

## Funcionalidades

- **Prateleira**: área de transferência temporária para arquivos e pastas. Ao arrastar um item para uma pasta no Finder, o arquivo é movido e removido da prateleira. Segure `Option` ao arrastar para forçar cópia. Inclui modo congelado para acesso rápido fixo e botão para remover itens individualmente.
- **Recentes**: exibe exclusivamente capturas de tela e gravações de vídeo em tela, com navegação por páginas para visualizar registros anteriores.
- **Downloads**: lista os arquivos recentes da pasta `~/Downloads` com abertura direta em um clique.
- **Notas**: bloco de notas rápidas opcional com salvamento automático local.
- **Pré-visualização no hover**: exibe imagens, vídeos e PDFs ao repousar o cursor sobre qualquer item, usando `QLPreviewView`.
- **Menu de contexto**: clique com o botão direito para copiar a imagem diretamente para a área de transferência, copiar o arquivo, abrir ou revelar no Finder.
- **Layout via Kanban**: janela de personalização para mover módulos entre Lado Esquerdo, Lado Direito e Ocultos, reordenar itens e alternar o tamanho dos painéis (Pequeno, Médio ou Grande).
- **Posicionamento responsivo**: acompanha as dimensões e a posição do Dock e desloca os painéis para cima quando o Dock ocupa toda a largura útil.
- **Iniciar com o sistema**: opção para registrar ou remover um `LaunchAgent` do usuário.

## Requisitos

- macOS 12 ou superior
- Python 3.10 ou superior
- Pacotes PyObjC:
  - `pyobjc-framework-Cocoa`
  - `pyobjc-framework-Quartz`
  - `pyobjc-framework-QuickLookThumbnailing`
  - `pyobjc-framework-ApplicationServices`

## Execução em desenvolvimento

Usando `uv`:

```bash
uv run src/dockflow/__init__.py
