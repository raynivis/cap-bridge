# CapBridge: planejamento do projeto

> Software genérico, feito só em Python, para placas de captura HDMI USB "sem marca".
> Junta o vídeo (que o sistema vê como webcam) e o áudio (que o sistema vê como microfone/entrada de som) numa única janela sincronizada, pronta para ser transmitida no Discord, Parsec e similares.

---

## 1. O problema

Placas de captura HDMI USB genéricas (aquelas pretas com "HDMI Video Capture" escrito) **não têm software próprio**. Elas funcionam sem driver porque usam dois padrões USB do sistema:

| Parte | Padrão USB                | Como aparece no Windows                                                                 | Como aparece no Linux |
| ----- | ------------------------- | --------------------------------------------------------------------------------------- | --------------------- |
| Vídeo | **UVC** (USB Video Class) | Câmera, na lista de webcams (ex.: "USB Video", "USB3. 0 capture")                       | `/dev/videoN`         |
| Áudio | **UAC** (USB Audio Class) | Dispositivo de **entrada** de som (ex.: "Digital Audio Interface", "USB Digital Audio") | placa ALSA/PipeWire   |

Resultado: o vídeo do console vai para um lugar e o áudio para outro. Para jogar olhando o PC ou transmitir:

- O Discord só deixa compartilhar **a câmera sem som**, ou **uma janela/tela com o som dela**. A câmera sozinha não leva o áudio.
- O Parsec transmite a **tela inteira + o áudio de saída do PC**. Se ninguém estiver "tocando" o áudio da placa nos alto-falantes, o som não vai.
- O "Escutar este dispositivo" do Windows funciona, mas tem atraso diferente do vídeo e não tem ajuste fino.
- O OBS resolve, mas é pesado e complicado para quem só quer ver o console.

**Objetivo do CapBridge:** um programa leve que abre a câmera da placa, toca o áudio da placa na saída de som do PC **com atraso ajustável para sincronizar com o vídeo** e mostra tudo numa janela limpa (sem bordas/tela cheia), fácil de compartilhar.

---

## 2. O hardware (o que esperar desse tipo de placa)

A grande maioria dessas placas usa chips da **MacroSilicon**:

| Chip                                        | USB | Vídeo típico                                              | Observações                                                   |
| ------------------------------------------- | --- | --------------------------------------------------------- | ------------------------------------------------------------- |
| **MS2109** (o mais comum, igual ao da foto) | 2.0 | 1080p30 só em **MJPEG**; YUY2 só em resoluções/fps baixos | Áudio com defeito conhecido (ver abaixo). VID:PID `534d:2109` |
| **MS2130** (modelos "USB 3.0")              | 3.0 | 1080p60 em YUY2 e MJPEG                                   | Melhor qualidade, menos latência                              |
| MS2100/MS2106                               | 2.0 | Captura analógica (AV)                                    | Mesmo defeito de áudio do MS2109                              |

### 2.1 Defeito de áudio do MS2109 (importante)

O descritor USB do MS2109 mente sobre o formato do áudio. No kernel Linux, o patch que corrigiu isso registra que esses aparelhos dizem ser 96 kHz mono, mas na verdade são 48 kHz estéreo, com os canais trocados e transferências desalinhadas.

Consequências para o projeto:

- **Windows:** dependendo do driver, o áudio aparece como mono/96 kHz. O app precisa testar formatos e permitir forçar **48 kHz estéreo**.
- **Canais L/R podem vir invertidos.** O app precisa de uma opção **"Inverter canais esquerdo/direito"**.
- **Linux:** kernels a partir de 2020 já têm o quirk, então costuma funcionar direto.

### 2.2 Formato de vídeo

- O OpenCV no Windows abre a câmera em YUY2 por padrão, o que no MS2109 limita a resolução/fps. **É preciso pedir MJPEG explicitamente** (`CAP_PROP_FOURCC = 'MJPG'`) **antes** de definir a resolução.
- Testar os dois backends do Windows: `CAP_DSHOW` (DirectShow) e `CAP_MSMF` (Media Foundation). Com essas placas, o DSHOW costuma ser mais previsível para MJPEG 1080p.

### 2.3 Resultado real do probe (Fase 0, placa física testada)

Rodado com `tools/probe_devices.py --probe-video --probe-audio --record` numa placa física:

| Item | Esperado (teoria) | Medido na placa real |
| --- | --- | --- |
| VID:PID | `534D:2109` (MacroSilicon) | `345F:2109` — **clone/rebrand** do design MS2109 (mesmo PID, VID diferente) |
| Backend de vídeo | DSHOW mais previsível | **Confirmado**: DSHOW funciona; **MSMF trava** (sem resposta) em todos os formatos testados |
| FOURCC | MJPEG 1080p30 disponível pedindo `CAP_PROP_FOURCC='MJPG'` | **Não disponível**: a placa só entrega **YUY2**, independente de pedir MJPG ou YUY2 |
| Melhor resolução real | 1080p30 em MJPEG | **1280x720 ≈ 23 fps reais** (YUY2, DSHOW). 1080p30 cai pra ~10 fps; 1080p60 é inutilizável (~1.5 fps) |
| Áudio | Pode aparecer como 96 kHz mono (defeito do MS2109) | **48 kHz estéreo nativo** via WASAPI, sem o defeito — `44100` e `96000` são rejeitados pelo driver |
| Canais L/R | Podem vir trocados | Com áudio real tocando, níveis RMS em L e R ficaram próximos (0,045 vs 0,044) — **sem evidência de inversão grosseira**, mas o teste não é conclusivo (precisa de uma fonte com canais bem diferentes entre si, ex. teste de balanço hard-left/hard-right) |

**Consequência prática para o MVP:** não assumir MJPEG 1080p como padrão. O app deve negociar explicitamente `DSHOW + YUY2 + 1280x720`, com 1080p como opção manual sabendo que custa fps. Manter MSMF como opção, mas não como padrão, e com timeout de segurança ao abrir (essa placa trava nele).

**Atualização (Fase 3):** a linha "FOURCC" acima só é verdadeira para o **cv2.VideoCapture do OpenCV** — não é uma limitação da placa. Confirmado manualmente que o app Câmera do Windows consegue **1920x1080@60 em MJPEG de verdade** nessa mesma placa. O problema é que o wrapper DSHOW do OpenCV nunca negocia MJPG nela (sempre volta YUY2, mesmo pedindo `CAP_PROP_FOURCC='MJPG'`, com ou sem `CAP_PROP_CONVERT_RGB=0`), e o backend MSMF do OpenCV trava ao abrir. Listando os formatos com `ffmpeg -f dshow -list_options`, a placa anuncia MJPEG até 1920x1080@60 normalmente — e capturando com o próprio `ffmpeg -f dshow -vcodec mjpeg ...` (que constrói o grafo DirectShow sem passar pelo OpenCV) isso realmente funciona, medido 1920x1080 a ~60fps sustentado. Por isso a Fase 3 trocou o backend de captura de vídeo do `cv2.VideoCapture` para um processo `ffmpeg` (ver checklist da Fase 3) — a limitação era do OpenCV, não do hardware.

---

## 3. Escopo

### Objetivos (v1)

1. Listar as câmeras e as entradas/saídas de áudio do sistema **pelo nome**, numa tela inicial onde o usuário escolhe manualmente qual câmera e qual áudio usar (sem depender de pareamento automático por VID/PID, que é frágil entre placas genéricas diferentes — ver seção 2.3). Oferecer **presets de resolução/formato** (ex.: 1280x720 YUY2, 1920x1080 YUY2/MJPG) para o usuário testar ao vivo e ver qual funciona melhor na placa dele.
2. Mostrar o vídeo numa janela com tela cheia, modo sem bordas e "sempre no topo".
3. Tocar o áudio da placa numa saída escolhida (padrão do sistema ou outra), com baixa latência.
4. **Ajuste de sincronia** (slider de atraso de áudio em ms) e **correção de drift** para sessões longas.
5. Controles de volume, mudo e inversão de canais.
6. Salvar as configurações (dispositivos, resolução, atraso etc.) e restaurar na próxima abertura.
7. Overlay opcional com FPS, latência estimada e nível de áudio.

### Objetivos (v2, opcional)

- **Saída como câmera virtual** (via `pyvirtualcam`) para usar em apps que aceitam câmera.
- Saída de áudio direcionada a um cabo virtual (VB-Cable) para mandar o som só para um app.
- Gravação simples em arquivo (MP4) com PyAV.
- Screenshot com uma tecla.
- Filtros leves: recorte (crop), escala, desentrelaçamento.

### Fora do escopo

- Streaming direto para Twitch/YouTube (isso é trabalho do OBS).
- Criar um dispositivo de áudio virtual (exige driver em modo kernel, não é possível em Python puro; usar VB-Cable se necessário).
- Edição de vídeo.

---

## 4. Versão do Python

**Recomendação: Python 3.14** (versão estável atual, já na série de manutenção 3.14.x).

Por quê:

- Todas as bibliotecas principais já publicam wheels para 3.14: **PySide6 ≥ 6.10** (o suporte a 3.14 entrou no 6.10), **pyvirtualcam 0.15** (tem wheel `cp314` para Windows x64), **OpenCV** (usa wheel `abi3`, que serve para qualquer 3.x recente), **NumPy 2.x**, **sounddevice**.
- O Python 3.15 é muito recente; algumas bibliotecas com código nativo podem ainda não ter wheels.
- **Plano B:** Python 3.13, caso alguma dependência dê problema no 3.14.

> Não usar a build _free-threaded_ (sem GIL) por enquanto. O Qt pede cuidados extras sem o GIL, e o trabalho pesado (decodificar vídeo, mover áudio) já roda em código nativo que libera o GIL.

---

## 5. Stack de bibliotecas

| Função                               | Biblioteca                                     | Motivo                                                                                                      |
| ------------------------------------ | ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Interface gráfica                    | **PySide6** (Qt 6, licença LGPL)               | Janela nativa, renderização eficiente (`QImage` → `QPixmap`/OpenGL), tela cheia, atalhos e sinais/threads   |
| Captura de vídeo                     | **opencv-python** (`cv2`)                      | Abre UVC via DSHOW/MSMF/V4L2, decodifica MJPEG, simples                                                     |
| Captura e saída de áudio             | **sounddevice** (PortAudio)                    | Baixa latência, WASAPI no Windows, entrega arrays NumPy                                                     |
| Buffers/processamento                | **numpy**                                      | Ring buffer de áudio, conversões de frame                                                                   |
| Nomes das câmeras                    | **cv2-enumerate-cameras**                      | O OpenCV sozinho só enxerga índices (0, 1, 2…); este pacote devolve **nome + VID/PID + índice** por backend |
| Câmera virtual (v2)                  | **pyvirtualcam**                               | Envia frames para a OBS Virtual Camera / Unity Capture                                                      |
| Gravação/alternativa de captura (v2) | **PyAV** (`av`)                                | FFmpeg em Python: timestamps reais, gravação em MP4, captura via `dshow` com áudio e vídeo juntos           |
| Configuração                         | `json` + `pathlib` (stdlib)                    | Simples; salvo em `%APPDATA%/CapBridge/config.json`                                                         |
| Logs                                 | `logging` (stdlib)                             | Arquivo de log para diagnóstico                                                                             |
| Empacotamento                        | **PyInstaller** ou **pyside6-deploy** (Nuitka) | Gerar um `.exe` para quem não tem Python                                                                    |

### Alternativa avaliada: Qt Multimedia

O PySide6 tem `QCamera` + `QAudioSource`/`QAudioSink`, que fariam tudo dentro do Qt. Ficou como **alternativa** porque:

- o controle de formato (forçar MJPEG, 48 kHz estéreo) é mais limitado;
- é mais difícil medir e ajustar a latência fina.

Vale um protótipo rápido na Fase 0 para comparar.

---

## 6. Arquitetura

```
                    ┌──────────────────────── CapBridge ────────────────────────┐
                    │                                                           │
 Placa (UVC) ──────►│ VideoWorker (QThread)                                     │
  MJPEG 1080p       │   cv2.VideoCapture → frame + timestamp                    │
                    │   mantém só o ÚLTIMO frame (descarta atrasados) ────────► │──► VideoView (janela)
                    │                                                           │     tela cheia / sem borda
                    │                                                           │
 Placa (UAC) ──────►│ AudioEngine                                               │
  48 kHz estéreo    │   InputStream (callback) ──► RingBuffer (numpy) ──►       │
                    │                               │ atraso ajustável          │
                    │                               │ correção de drift         │
                    │   OutputStream (callback) ◄───┘ volume / mudo / L↔R ────► │──► Saída de som do PC
                    │                                                           │     (Discord/Parsec pegam daqui)
                    │ SyncController: atraso alvo, estatísticas, auto-ajuste     │
                    │ DeviceManager: lista/pareia dispositivos, hot-plug         │
                    │ Settings: carrega/salva JSON                               │
                    └───────────────────────────────────────────────────────────┘
```

### 6.1 Módulos

| Módulo                  | Responsabilidade                                                                                                                                                                                                                 |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `devices.py`            | Listar câmeras (`cv2_enumerate_cameras`) e áudio (`sounddevice.query_devices()`), **parear** câmera ↔ áudio da mesma placa (por VID/PID, nome parecido, ou "Digital Audio Interface" / "USB Digital Audio"), detectar desconexão |
| `video.py`              | `VideoWorker`: abre a câmera com backend e FOURCC certos, lê em loop, marca o timestamp (`time.perf_counter_ns()`), emite o frame para a UI. Política **"latest frame wins"**: nunca acumula fila                                |
| `audio.py`              | `AudioEngine`: `InputStream` e `OutputStream` **separados** (são dispositivos diferentes, e o WASAPI não faz duplex entre dois aparelhos), ring buffer, atraso, drift, volume, inversão L/R, medidor de nível (VU)               |
| `sync.py`               | Calcula a latência estimada de cada caminho, aplica o atraso alvo e expõe estatísticas                                                                                                                                           |
| `ui/main_window.py`     | Janela principal, painel de controles recolhível, overlay, atalhos                                                                                                                                                               |
| `ui/settings_dialog.py` | Escolha de dispositivos, resolução/fps, backend, saída de áudio                                                                                                                                                                  |
| `config.py`             | Leitura/gravação de config com valores padrão                                                                                                                                                                                    |
| `virtualcam.py` (v2)    | Enviar os frames para o `pyvirtualcam`                                                                                                                                                                                           |
| `recorder.py` (v2)      | Gravação com PyAV                                                                                                                                                                                                                |

### 6.2 Threads

- **Thread da UI (Qt):** só desenha e trata eventos.
- **VideoWorker (QThread):** `cap.read()` é bloqueante; fica isolado. O frame chega à UI por sinal Qt (conexão enfileirada) e a UI desenha só o mais recente.
- **Callbacks do PortAudio:** rodam em threads de áudio do sistema. **Regra:** nada de alocação pesada, log ou lock longo dentro do callback; só copiar arrays para/do ring buffer.

---

## 7. Sincronização áudio/vídeo (o coração do projeto)

### 7.1 De onde vem a dessincronia

Os dois caminhos têm latências diferentes:

| Etapa                                                 | Vídeo          | Áudio         |
| ----------------------------------------------------- | -------------- | ------------- |
| Hardware da placa (codificar MJPEG / empacotar áudio) | ~1–2 frames    | poucos ms     |
| Transporte USB + buffer do driver                     | 1–3 frames     | 10–30 ms      |
| Decodificar + desenhar + vsync do monitor             | 1–2 frames     | n/a           |
| Buffer de saída do PortAudio                          | n/a            | 10–40 ms      |
| **Total típico**                                      | **~70–150 ms** | **~30–70 ms** |

Na prática **o áudio chega antes do vídeo**, então a solução é **atrasar o áudio** pela diferença. Esse atraso é guardado no ring buffer.

### 7.2 Estratégia

1. **Atraso base automático:** soma as latências conhecidas (`stream.latency` do sounddevice + fps × frames de buffer estimados) e define um atraso inicial (ex.: 80 ms).
2. **Ajuste manual:** slider de **0 a 500 ms** com passos de 5 ms e atalhos (`[` / `]`). Salvo por par de dispositivos.
3. **Ferramenta de calibração (opcional):** o usuário roda algo com som e imagem simultâneos (ex.: um vídeo de "sync test" no console/celular via HDMI). O app detecta o pico de brilho no vídeo e o pico de volume no áudio, mede a diferença e sugere o atraso.
4. **Correção de drift:** o relógio da placa (48 kHz "dela") e o relógio da saída do PC nunca são idênticos. Em uma hora o áudio pode escorregar centenas de ms ou estourar o buffer. Solução:
     - monitorar o nível do ring buffer;
     - se ficar acima do alvo, **descartar** algumas amostras; se ficar abaixo, **repetir/interpolar** algumas (ou fazer um micro-resample de ±0,1%), sempre de forma imperceptível;
     - se estourar (underrun/overrun), reposicionar no atraso alvo e registrar no log.

### 7.3 Vídeo com o mínimo de atraso

- Pedir MJPEG + resolução/fps nativos do console (1080p30 no MS2109, 1080p60 no MS2130).
- `CAP_PROP_BUFFERSIZE = 1` quando o backend aceitar.
- Descartar frames antigos (só o último é desenhado).
- Desenhar com `QOpenGLWidget` ou `QLabel` + `QPixmap` (começar simples e medir).

---

## 8. Como usar com Discord e Parsec

| App                                          | Como funciona                                                                               | O que o CapBridge faz                                                                                   |
| -------------------------------------------- | ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| **Discord** (Windows)                        | Compartilhar **janela de aplicativo** transmite o vídeo da janela + **o áudio daquele app** | Basta compartilhar a janela do CapBridge. O áudio que ele toca vai junto, já sincronizado               |
| **Parsec**                                   | Transmite a **tela inteira** + o **áudio de saída** do PC                                   | Abrir o CapBridge em tela cheia no monitor que o Parsec captura. O áudio sai na saída padrão            |
| Apps que só aceitam câmera (Meet, Zoom etc.) | Câmera + microfone                                                                          | Modo v2: câmera virtual (`pyvirtualcam`) + áudio num cabo virtual (VB-Cable) escolhido como "microfone" |

**Cuidados:**

- O modo **"sem bordas / sem overlay"** é importante para a transmissão não mostrar os controles. Os controles aparecem só ao passar o mouse e somem depois de 2 s.
- Ter um modo **"janela minimizada continua tocando áudio"**, mas avisar que alguns apps param de capturar janelas minimizadas.

---

## 9. Interface (rascunho)

```
┌───────────────────────────────────────────────────────────┐
│                                                           │
│                    [ vídeo do console ]                   │
│                                                           │
│                                                           │
│ ───────────────────────────────────────────────────────── │  ← barra que aparece
│ 📷 USB Video ▾  🔊 Digital Audio ▾  1080p30 MJPG ▾        │     ao mexer o mouse
│ Vol ▬▬▬▬▬▬○──  🔇  Atraso áudio: ──○──── 85 ms  ⇄ L/R      │
│ [⛶ Tela cheia]  [📌 Sempre no topo]  [📊 Stats]  [⚙]       │
└───────────────────────────────────────────────────────────┘
```

**Atalhos:** `F11` tela cheia · `M` mudo · `[`/`]` atraso −/+5 ms · `F3` stats · `S` screenshot · `Esc` sai da tela cheia.

---

## 10. Estrutura de pastas

```
capbridge/
├── pyproject.toml
├── README.md
├── PLANEJAMENTO.md
├── src/capbridge/
│   ├── __main__.py          # python -m capbridge
│   ├── app.py               # cria QApplication, injeta dependências
│   ├── config.py
│   ├── devices.py
│   ├── video.py
│   ├── audio.py
│   ├── ringbuffer.py
│   ├── sync.py
│   ├── virtualcam.py        # v2
│   ├── recorder.py          # v2
│   └── ui/
│       ├── main_window.py
│       ├── video_view.py
│       ├── controls_bar.py
│       ├── stats_overlay.py
│       └── settings_dialog.py
├── tools/
│   ├── probe_devices.py     # lista tudo e testa formatos (diagnóstico)
│   └── latency_test.py      # mede o atraso áudio×vídeo
└── tests/
    ├── test_ringbuffer.py
    ├── test_drift.py
    └── test_devices_pairing.py
```

### `pyproject.toml` (esboço)

```toml
[project]
name = "capbridge"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
  "PySide6>=6.10",
  "opencv-python>=4.10",
  "numpy>=2.1",
  "sounddevice>=0.5",
  "cv2-enumerate-cameras>=1.1",
]

[project.optional-dependencies]
virtualcam = ["pyvirtualcam>=0.15"]
record = ["av>=14"]
dev = ["pytest", "ruff", "pyinstaller"]

[project.scripts]
capbridge = "capbridge.__main__:main"
```

> Conferir as versões mínimas no PyPI na hora de criar o ambiente.

---

## 11. Roadmap

### Fase 0: investigação (1–2 dias)

- [x] Script `probe_devices.py`: lista câmeras (nome, índice, VID/PID, backend) e áudio (nome, host API, canais, taxas suportadas).
- [x] Descobrir o chip da placa (VID:PID): `345F:2109`, clone/rebrand do MS2109 (ver seção 2.3).
- [x] Testar abrir o vídeo em DSHOW e MSMF, com MJPG e YUY2, em 720p/1080p; anotar fps real (ver seção 2.3 — DSHOW + YUY2 720p é o melhor caso).
- [x] Testar o áudio: 48 kHz estéreo vs. 96 kHz mono — confirmado 48 kHz estéreo nativo. L/R sem evidência de inversão, mas teste inconclusivo (precisa de fonte com canais assimétricos).
- [ ] Protótipo rápido com Qt Multimedia para comparar latência.

### Fase 1: MVP (vídeo + áudio sem sincronia fina)

- [x] Tela inicial de seleção: dropdowns de câmera, entrada de áudio e saída de áudio, mais presets de resolução/formato pra testar ao vivo.
- [x] Janela PySide6 mostrando o vídeo (VideoWorker). Versão simples: emite todo frame lido; a política "descarta atrasados" de verdade fica pra Fase 2 se o buffer acumular na prática.
- [x] Passthrough de áudio com sounddevice (InputStream → ring buffer → OutputStream). Testado de ponta a ponta na placa real: buffer fica estável (~26% ocupado), sem estourar.
- [x] Tela cheia, volume, mudo — testados.

### Fase 2: sincronia e robustez

- [x] Slider de atraso (0–500ms) + atalhos `[`/`]` (±5ms).
- [x] Correção de drift no ring buffer. Medido na placa real: ~16ms/s de descompasso entre o clock da entrada (placa) e da saída (alto-falantes do PC) — bem mais que um drift "comum". A correção usa um passo proporcional ao tamanho do bloco de áudio (até 10% por callback, não um valor fixo em ms) pra escalar com qualquer taxa de drift, e `stretch()` (repete a última amostra) em vez de silêncio puro, menos perceptível. Testado 10s com a GUI completa rodando: buffer estável, 0 underruns/overruns.
- [x] Pareamento automático câmera ↔ áudio como sugestão opcional — botão "Sugerir áudio da mesma placa" na tela de seleção (heurística por nome: "USB Audio"/"Digital Audio"). Testado e funciona com a placa real.
- [x] Reconexão automática quando a placa é desplugada/replugada — implementada (vídeo: detecta falha repetida de leitura e tenta reabrir por nome/VID:PID; áudio: timer verifica `is_active()`, incluindo um detector de "sem callback há muito tempo", e reinicia). **Bug real encontrado no teste físico e corrigido:** abrir `cv2.VideoCapture` para um dispositivo que acabou de sumir pode travar por tempo indefinido (mesmo tipo de travamento visto na Fase 0 com formatos não suportados); como isso acontecia dentro do próprio loop de reconexão, ele nunca mais tentava de novo. Corrigido isolando a abertura numa thread auxiliar descartável com timeout de 8s — testado com uma câmera inexistente por 20s seguidos sem travar, tentando a cada ~1,5s. **Segundo bug encontrado no teste físico real** (sintoma: áudio reconectava, vídeo não): quando o timeout vencia mas a thread auxiliar conseguia abrir a câmera *depois*, esse `VideoCapture` ficava órfão numa fila que ninguém mais lia — nunca era liberado de verdade (dependia do coletor de lixo, que pode demorar), prendendo o dispositivo físico e bloqueando a tentativa seguinte no mesmo dispositivo. Corrigido com um sinalizador de abandono + uma varredura (`_reap_abandoned`) que libera essas capturas órfãs antes de cada nova tentativa. Testado em isolado (unit test) e com a placa real (uso normal, sem travamento nem vazamento). Reconexão completa após desplugue físico real ainda não foi testada de novo depois dessa correção.
- [x] Config persistente — feito já na Fase 1, ampliado agora pra guardar nome/VID:PID (mais robusto que só índice) e o atraso escolhido.
- [x] Overlay de stats (F3): fps de captura, nível do buffer de áudio em ms (atual vs. alvo), contadores de underrun/overrun. (fps de desenho da UI não incluído — o fps de captura já é o indicador relevante aqui.)
- [x] **Ajuste de UX pós-teste real:** a barra de controles (volume/dispositivos/etc.) nunca mostra mensagens transitórias de "tentando reconectar" — reconexão de áudio agora é silenciosa. Erros reais (ex.: falha ao iniciar áudio) aparecem como notificação sobre a própria tela de vídeo, não na barra.
- [x] **Terceiro bug de reconexão encontrado no teste físico e corrigido:** um desplugue/replugue rápido (poucos segundos) muitas vezes não faz `cap.read()` falhar — o grafo do DirectShow fica "congelado", devolvendo sempre sucesso com o mesmo frame antigo, sem nunca sinalizar erro. A detecção por "falhas de leitura seguidas" nunca disparava nesse caso. Adicionado um segundo detector: compara uma amostra subsampleada de cada frame; se a imagem não mudar por 5s, trata como desconexão e força reabertura. Testado 9s com vídeo real mudando: nenhum falso positivo. **Confirmado funcionando pelo usuário com desplugue físico real.**

### Fase 3: acabamento ✅ concluída (confirmada pelo usuário)

- [x] Barra de controles que some sozinha, modo sem bordas, sempre no topo.
  - Duas versões anteriores (auto-esconder a barra no hover do mouse + botão "Sem bordas"/arraste manual; depois barra sempre visível em tela cheia) foram testadas e corrigidas pelo usuário até chegar no comportamento final.
  - Versão final:
    - Em **janela normal**: a barra de controles (`controls_container`) fica sempre visível.
    - Em **tela cheia** (F11 ou botão): a barra fica **escondida** (`controls_container.setVisible(False)`) e a janela já fica sem bordas automaticamente (`showFullScreen()` do Qt remove a moldura sozinho, sem precisar de `FramelessWindowHint`). Pra sair, basta apertar **ESC** (atalho já mapeado, funciona mesmo com a barra escondida) — a barra volta a aparecer na janela normal.
    - Ao entrar em tela cheia aparece um aviso temporário sobre o vídeo ("Tela cheia — pressione ESC para sair.") que some sozinho depois de alguns segundos.
  - O botão "Sempre no topo" (`WindowStaysOnTopHint`) foi **removido** — o usuário reportou que não funcionava na prática, e não há no momento uma necessidade clara que justifique investigar mais. Campo `config.Settings.always_on_top` também removido.
  - Testado contra o hardware real (câmera `[DSHOW] USB Video 345F:2109` + áudio real): entrar/sair de tela cheia escondendo/mostrando a barra corretamente, sem quebrar a captura nem o áudio.
- [x] Ferramenta de calibração automática do atraso.
  - `calibration.DelayCalibrator`: compara o instante do maior salto de brilho (vídeo, via `VideoWorker.brightness_sample`) com o instante do maior salto de nível de áudio (via `AudioEngine.recent_levels()`), e sugere `delay_ms = (onset_vídeo - onset_áudio) * 1000`, limitado a 0–500ms.
  - Testado com dados sintéticos (salto de vídeo em t=10.200s, salto de áudio em t=10.080s → sugeriu ~120ms, dentro do esperado) e com caso vazio (retorna `None` corretamente).
  - Botão "Calibrar atraso" na barra: arma uma janela de 6s, mostra aviso pra usuário fazer um som com imagem nítida (palma, flash), e ao final aplica o atraso sugerido no slider — ou avisa que não detectou um evento claro.
  - **Ainda não validado com um evento sincronizado real** (som + flash genuínos vindos da placa de captura) — só testado tecnicamente (sem crashes, sem travar vídeo/áudio) e com dados sintéticos. Recomado um teste real do usuário antes de confiar no valor sugerido no dia a dia.
- [x] Inversão L/R e forçar formato de áudio.
  - Checkbox "Inverter L/R" na barra, ligado a `AudioEngine.invert_channels` (já existia no motor de áudio desde a Fase 2, só faltava a UI), persistido em `config.Settings.invert_channels`.
  - `devices.AUDIO_FORMAT_PRESETS`: combo "Forçar formato de áudio" na tela de dispositivos com `Automático` + 5 combinações fixas (48000/44100/96000Hz × mono/estéreo). Quando não é "Automático", o `samplerate`/`channels` forçado substitui o valor padrão do dispositivo ao montar o `AudioEngine`.
  - Testado contra hardware real: forçar e trocar formato não quebrou o pipeline de áudio.
- [x] Empacotar em `.exe` (PyInstaller / pyside6-deploy) e testar numa máquina sem Python.
  - `pyinstaller --name CapBridge --windowed --onedir capbridge/__main__.py` gera `dist/CapBridge/CapBridge.exe` com todas as libs (PySide6, OpenCV, sounddevice/PortAudio, numpy) embutidas.
  - Testado rodando o `.exe` isolado (fora do venv, sem invocar `python`): abriu a tela de seleção de dispositivos normalmente. Não há máquina sem Python disponível para testar de verdade, então isso serve de proxy — o `.exe` não depende do Python do sistema nem do venv em tempo de execução.
  - `build/`, `dist/` e `*.spec` adicionados ao `.gitignore` (são artefatos gerados, não fazem parte do código-fonte).
- [x] Performance de vídeo (item não previsto originalmente, adicionado depois de o usuário reportar imagem travada comparado ao app Câmera do Windows, que roda 1080p60 sem travar na mesma placa).
  - Duas otimizações pequenas primeiro, sem mudar o backend de captura: `video._bgr_to_qimage` passou a usar `QImage.Format_BGR888` direto (sem `cv2.cvtColor` BGR→RGB a cada frame), e `main_window._on_frame` trocou `Qt.TransformationMode.SmoothTransformation` por `FastTransformation` no `pixmap.scaled(...)`. Ajudou, mas não resolveu — o usuário continuou reportando travamento, bem diferente do Câmera do Windows em 1080p60 "lisinho".
  - Investigação real (ver atualização na seção 2.3): o teto de fps não era do hardware, era do **OpenCV** — ele nunca negocia MJPG nessa placa (sempre volta YUY2) e o MSMF trava ao abrir. O ffmpeg, construindo o próprio grafo DirectShow, consegue MJPG normal: medido manualmente 1920x1080 a ~60fps sustentado (242 frames em ~4s), igual ao Câmera do Windows.
  - **Reescrita do backend de captura** (`video.py`): `VideoWorker` trocou `cv2.VideoCapture` por um processo `ffmpeg -f dshow -vcodec mjpeg ... -f rawvideo -pix_fmt bgr24 -` (via a dependência `imageio-ffmpeg`, que já traz o binário do ffmpeg embutido — não precisa instalar nada no sistema nem na máquina do usuário final). Uma thread auxiliar só lê o stdout do processo em frames de tamanho fixo (`width*height*3` bytes) e empilha numa fila pequena (no máximo 2, descarta o mais velho — mantém baixa latência); o loop principal consome com `queue.get(timeout=...)`, o que dá um timeout de verdade tanto pra abrir quanto pra detectar travamento no meio da captura.
  - Essa reescrita **simplificou a reconexão**: como sempre há uma referência direta ao `subprocess.Popen`, dar timeout em qualquer ponto mata o processo na hora — diferente do esquema antigo de "abandonar e colher depois" (`_pending_abandoned`/`_reap_abandoned`) que era necessário porque um `cv2.VideoCapture` podia travar indefinidamente dentro da própria chamada de abertura. Testado: ffmpeg falha em ~60ms quando o dispositivo não existe (nunca trava), e o detector de "imagem parada" (freeze) continua como rede de segurança extra.
  - `devices.VIDEO_PRESETS` reescrito: agora os presets pedem MJPG (`vcodec: "mjpeg"`) nas resoluções/fps testadas (1920x1080 e 1280x720, 30/60fps), com duas opções YUY2 mantidas como modo de compatibilidade (`pixel_format: "yuyv422"`) pra placas genéricas que não suportem MJPG de verdade. `CameraOption` perdeu os campos `backend`/`backend_name` (não fazem mais sentido — a captura não passa mais por um backend do OpenCV) e `list_camera_options()` passou a enumerar só uma vez (DSHOW, só pra listar nome/VID:PID). `config.Settings.camera_backend_name` removido.
  - Testado contra o hardware real: pipeline completo (câmera + áudio) sustentando 1920x1080@60fps real medido via a própria UI, reconexão rápida contra dispositivo inexistente e contra formato inválido (ambos falham em menos de 2s, sem travar), e o `.exe` empacotado com PyInstaller segue abrindo normalmente com o `ffmpeg` embutido (`_pyinstaller_hooks_contrib` já tem hook pra `imageio_ffmpeg`, nenhuma configuração extra precisou ser adicionada).
- [x] Boost de volume e piso mínimo de atraso de áudio (itens não previstos originalmente, adicionados depois de dois reports do usuário).
  - Volume: o slider ia só até 100%. Agora vai até **200%** (`volume_slider.setRange(0, 200)`), com um `%` mostrando o valor ao lado. Acima de 100% o sinal pode passar de ±1.0 — `AudioEngine._on_output` agora faz `np.clip(outdata, -1.0, 1.0)` nesse caso, pra não dar um clipping/estouro imprevisível no driver. Testado a 200% contra hardware real: sem crash, zero under/overruns.
  - Atraso: o usuário reportou áudio "picotado/engasgado" em todas as fontes, mesmo baixando o volume (ou seja, não era saturação — isso ajudou a eliminar a hipótese do boost de volume). Investigando o config real salvo, achamos `"delay_ms": 0` — provavelmente deixado assim por uma sugestão ruim da calibração automática (que então também não tinha piso mínimo).
  - Medido contra hardware real (câmera+áudio reais): com atraso-alvo de 0-20ms o buffer de áudio esvazia até 0ms repetidamente; a 50ms ele estabiliza entre 27-53ms num teste de 20s, sem nunca chegar a 0. Importante: esse esvaziamento **não conta como "underrun"** nas estatísticas do app, porque o `AudioEngine` preenche com silêncio em vez de deixar o PortAudio travar — por isso o contador de underruns não denunciava o problema, só o ouvido.
  - Corrigido com um piso de **50ms**: `delay_slider.setRange(50, 1000)` (`QSlider.setValue` já clampa sozinho qualquer valor salvo abaixo disso, então o config antigo com `delay_ms=0` do usuário já volta pra 50ms sem precisar editar o arquivo) e `calibration._MIN_SUGGESTED_DELAY_MS = 50.0` (a calibração automática nunca mais sugere um valor abaixo do piso seguro).
  - Mesmo com o piso de 50ms, o usuário reportou um "chiado de fundo" toda vez que o som tocava. Instrumentando `RingBuffer.drop()`/`stretch()` contra hardware real: a correção de drift (`_DRIFT_MAX_FRACTION = 0.1`, ou seja 10% do bloco do callback) estava tirando pedaços de **~113 frames (~2,35ms) de uma vez**, ~4x por segundo — grande o bastante pra criar uma descontinuidade audível (um estalo) a cada correção, porque `drop()` remove frames do meio de um áudio contínuo sem nenhum crossfade. Medido também que havia 10x mais capacidade de correção disponível do que o drift real da placa precisava (~92ms/s de capacidade contra ~9-16ms/s de necessidade real).
  - Reduzido `_DRIFT_MAX_FRACTION` de `0.1` para `0.03`: cada correção agora tira só ~0,7ms por vez (medido), em mais eventos (61 em 15s, vs 19 em 5s antes) — a mesma quantidade total de frames corrigidos, só que espalhada em passos bem menores, reduzindo a chance do estalo ser perceptível. Testado contra hardware real: buffer segue estável (29-54ms num teste de 15s com alvo de 50ms), sem underruns/overruns.
  - Reduzir o passo **não resolveu** — o usuário confirmou que o "chiado" continuava igual. Diagnóstico decisivo: desligando a correção de drift por completo (só pra teste, ~20-30s, sem deixar rodando assim por muito tempo porque aí o atraso derrapa sem limite), o chiado sumiu por completo. Confirma que o corte seco do `drop()` — não o volume, não o atraso em si — era a causa raiz.
  - Corrigido com um **crossfade de verdade** em `RingBuffer.drop()`: em vez de só avançar `read_pos` (corte seco), os ~32 samples logo depois do corte são suavizados com uma mistura linear a partir do último sample já tocado, em vez de pular direto pro valor cru do outro lado do corte. Testado (`fade=5` e `fade=8`, com e sem o corte cruzar a borda do buffer circular) sem exceções e com os valores de amostra corretos.
  - Com o crossfade, testado contra hardware real em vários atrasos-alvo baixos pra achar o piso mais baixo que não **esvazia** o buffer (gerando silêncio real, picotado — um problema diferente do chiado, mas que o piso de 50ms também evitava): a 0-20ms o buffer ainda chegava a 0 algumas vezes em 18-20s; a partir de **30ms** nunca mais chegou a 0 num teste de 25s (mínimo ~5-9ms, zero underruns/overruns). Piso ajustado de 50ms pra 30ms nessa rodada.
  - **Decisão final do usuário**: mesmo com o crossfade, o chiado continuava perceptível com a correção ligada — o usuário preferiu explicitamente abrir mão da correção de drift (que ele mesmo confirmou deixar o áudio 100% limpo no teste de diagnóstico) e voltar o piso do slider pra **0ms** (`delay_slider.setRange(0, 1000)`, `calibration._MIN_SUGGESTED_DELAY_MS = 0.0`). A chamada a `_drift_correct()` em `AudioEngine._on_output` foi **desligada** (comentada, com o porquê explicado na docstring do módulo) — o código de `RingBuffer.drop()`/`stretch()`/`_drift_correct()` continua no repositório, só não é mais chamado. Troca aceita conscientemente: sem a correção, numa sessão bem longa o atraso real pode ir se afastando aos poucos do valor configurado (drift medido ~9-16ms por segundo nessa placa), sem nada corrigindo automaticamente — mas o usuário confirmou que, pro uso dele, o áudio limpo valia mais que essa garantia de longo prazo. **Confirmado pelo usuário: "ficou perfeito" no teste final.**

### Fase 4: extras (v2)

- [ ] Câmera virtual (`pyvirtualcam`).
- [ ] Gravação MP4 (PyAV).
- [ ] Screenshot.
- [ ] Suporte Linux testado (V4L2 + PipeWire).

---

## 12. Riscos e como lidar

| Risco                                                                        | Impacto                           | Mitigação                                                                                     |
| ---------------------------------------------------------------------------- | --------------------------------- | --------------------------------------------------------------------------------------------- |
| OpenCV não expõe nomes de câmera e o índice muda ao plugar outro dispositivo | Abre a câmera errada              | Usar `cv2-enumerate-cameras` e salvar **nome + VID/PID**, não só o índice                     |
| MS2109 só entrega 1080p30 em MJPEG; decodificar custa CPU                    | Uso de CPU alto em PC fraco       | Opção de 720p; medir; avaliar PyAV com decodificação por hardware                             |
| Áudio no Windows aparece como 96 kHz mono                                    | Som estranho ou mono              | Testar formatos na abertura; permitir forçar 48k estéreo; fallback para o host API MME/WASAPI |
| Drift de relógio entre placa e saída                                         | Dessincronia crescente ou estalos | Correção de drift (seção 7.2)                                                                 |
| Latência do vídeo varia entre backends                                       | Atraso inconsistente              | Salvar o atraso por backend + dispositivo; recalibrar                                         |
| Discord não captura janela minimizada/oculta                                 | Transmissão congela               | Documentar; manter a janela visível (ou usar câmera virtual)                                  |
| GIL e UI travando com 60 fps                                                 | Vídeo engasgando                  | Decodificação e cópia em código nativo (liberam o GIL); UI só recebe o último frame           |
| Câmera virtual depende da OBS instalada                                      | Funcionalidade v2 não funciona    | Deixar opcional e detectar o backend disponível                                               |

---

## 13. Testes

**Automatizados (pytest):**

- Ring buffer: escrita/leitura, wrap-around, atraso exato em amostras.
- Drift: simular entrada a 48 000 Hz e saída a 48 010 Hz por "1 hora" e verificar que o nível do buffer fica estável.
- Pareamento de dispositivos com listas falsas de nomes.

**Manuais (checklist):**

- [ ] PS5/PS4/Switch/Xbox em 1080p e 720p.
- [ ] Desplugar e replugar a placa com o app aberto.
- [ ] 1 h contínua sem dessincronia perceptível nem estalos.
- [ ] Discord: compartilhar janela, conferir som e sincronia do lado de quem assiste.
- [ ] Parsec: conectar de outro PC, conferir som e sincronia.
- [ ] PC sem Python rodando o `.exe`.

---

## 14. Referências úteis

- Patch do kernel Linux com o quirk do MS2109 (formato real do áudio): https://lore.kernel.org/r/20200702071433.237843-1-marcan@marcan.st
- pyvirtualcam: https://github.com/letmaik/pyvirtualcam
- PySide6 (notas de versão e suporte ao Python 3.14): https://doc.qt.io/qtforpython-6/release_notes/pyside6_release_notes.html
- sounddevice: https://python-sounddevice.readthedocs.io
- cv2-enumerate-cameras: https://pypi.org/project/cv2-enumerate-cameras/
- PyAV: https://pyav.basswood-io.com
