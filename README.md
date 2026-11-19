# NormaCopilot

[![Tests y Docker](https://github.com/PedroFlores199/NormaCopilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PedroFlores199/NormaCopilot/actions/workflows/ci.yml)

**Consulta legislación laboral española y comprueba cada cita en el BOE.** Un grafo de LangGraph planifica la búsqueda, recupera artículos con PostgreSQL/pgvector, selecciona evidencia y descarta citas que no coincidan con el texto original.

![Consulta y fuentes del BOE](docs/demo.gif)

| En un minuto | Qué puedes comprobar |
| --- | --- |
| Preguntar | Consulta en lenguaje natural y pasos del sistema en pantalla. |
| Verificar | Citas literales con artículo, norma, vigencia y enlace al BOE. |
| Buscar | Recuperación híbrida vectorial y texto completo, fusionada y reordenada. |
| Abstenerse | Si no queda evidencia contrastable, la respuesta indica que no lo sabe. |
| Calcular | Herramienta de calendario con días naturales/laborables y festivos explícitos. |
| Medir | 82 preguntas de referencia (ajuste, prueba y fuera del corpus), 4 configuraciones y trazas locales de Langfuse. |

**Stack:** Python 3.12 · FastAPI · LangGraph · PostgreSQL/pgvector · Ollama o API compatible · Langfuse · Docker.

## Probarlo

```bash
git clone https://github.com/PedroFlores199/NormaCopilot.git
cd NormaCopilot
docker compose up --build -d
```

Abre [localhost:5101](http://localhost:5101). La primera ejecución descarga `qwen3:4b` y `nomic-embed-text` (unos 2,8 GB), indexa la captura del BOE incluida; puede tardar varios minutos. Si ya lo habías arrancado con una versión anterior, la base y la captura viven en volúmenes: `docker compose down && docker volume rm normacopilot_pg-data normacopilot_corpus` y vuelve a levantarlo para reindexar (los modelos se conservan). `GET /health` confirma la disponibilidad. El modelo local funciona sin clave de pago. Una consulta con CPU puede tardar varios minutos; la API permite hasta cinco minutos por generación. La captura mantiene su fecha de recuperación. La actualización consulta el BOE; las preguntas utilizan el corpus ya indexado.

En Apple Silicon, ejecutar Ollama nativo aprovecha Metal; el contenedor de Ollama utiliza CPU. Para el modo nativo: levanta solo `docker compose up -d postgres`, arranca Ollama en el puerto 11435, descarga ambos modelos y ejecuta `uv sync --extra test` y `uv run uvicorn app.main:app --port 5101`. `.env.example` recoge la configuración. No se incluyen secretos reales.

Para usar una API compatible: configura `LLM_PROVIDER=api`, `API_BASE`, `API_KEY` y `API_MODEL`. Los embeddings siguen ejecutándose con Ollama. El código valida respuestas estructuradas y mantiene el verificador con ambos proveedores. La medición incluida se ha realizado con Ollama; no se atribuyen resultados al proveedor remoto.

## Qué contiene

```mermaid
flowchart LR
  BOE[API del BOE] --> Ingesta[Versiones por fecha / artículos]
  Ingesta --> PG[(PostgreSQL / texto completo / pgvector)]
  Usuario[Pregunta] --> Guardas[Control de entrada]
  Guardas --> Plan[Planificar / herramientas]
  Plan --> Buscar[Búsqueda híbrida / re-ranking]
  PG --> Buscar
  Buscar --> Seleccionar[Seleccionar citas]
  Buscar -- sin pasajes --> Verificar
  Seleccionar --> Verificar[Contrastar citas literales y completas]
  Verificar -- sin citas con filtro de norma --> Ampliar[Repetir sin filtro]
  Ampliar --> Buscar
  Verificar --> SSE[Streaming / respuesta y fuentes]
  Plan --> LF[Langfuse / latencia y tokens]
  Seleccionar --> LF
```

| Carpeta | Responsabilidad |
| --- | --- |
| `app/corpus.py` | API del BOE, selección de versión vigente, fragmentación y manifiestos. |
| `app/retrieval.py` | Texto completo español, búsqueda vectorial HNSW y fusión RRF. |
| `app/agents.py` | Grafo, selección de evidencia y verificación. |
| `app/models.py` | Modelos locales o API, JSON Schema y consumo de tokens. |
| `app/guardrails.py` | Patrones de datos personales, intentos de sobreescritura, citas y calendario. |
| `app/static` | Interfaz, streaming y enlaces de evidencia. |
| `evaluation` | Preguntas, referencias, resultados medidos y condiciones. |
| `observability` | Despliegue local de Langfuse, derivado del Compose oficial. |
| `scripts` | Ingesta, reconstrucción de la captura y prueba de humo contra la API. |

El corpus incluye el Estatuto de los Trabajadores, Prevención de Riesgos Laborales y Ley General de la Seguridad Social, con sus artículos (también los *bis*) y sus disposiciones adicionales, transitorias, derogatorias y finales: **4.736 pasajes con las versiones vigentes el 15-11-2026**. Cada fragmento conserva su procedencia y fecha, y el título del precepto va aparte, no como pasaje. `PYTHONPATH=. python scripts/snapshot.py --download --as-of 2026-11-15` reconstruye la captura desde la API del BOE. `WEEKLY_UPDATES=true` programa una actualización los domingos a las 04:00, hora de Madrid; el servicio debe permanecer encendido.

## Resultados medidos

Medición del 15-11-2026 con 50 preguntas sobre los artículos 1 a 50 del Estatuto y `qwen3:4b`; conjunto y resultado completos incluidos.

| Configuración | Artículo recuperado @6 | Citas literales válidas | Respuesta con artículo esperado |
| --- | ---: | ---: | ---: |
| Híbrida | 90 % | 97,4 % | 84 % |
| Con re-ranking | 94 % | 98,8 % | 92 % |

El verificador no es una configuración más: quita las citas que no puede contrastar, así que tras él las citas válidas son el 100 % por definición. Su efecto medido fue **1 cita descartada de 86 y 1 abstención en 50 preguntas**. Una cita válida no demuestra una interpretación jurídica correcta, y esto no es una evaluación semántica tipo RAGAS.

**Estas cifras son anteriores a los arreglos del troceado, de la búsqueda léxica y del verificador, y hay que volver a medirlas.** La evaluación ya incluye las líneas base de solo vectores y solo texto completo, exige también la norma en los aciertos, guarda las citas, y añade 22 preguntas de la LPRL y la LGSS y 10 fuera del corpus como conjunto de prueba que no se ha usado para ajustar. [Informe y metodología](evaluation/REPORT.md).

54 pruebas, 3 de ellas contra PostgreSQL/pgvector real, cubren la vigencia temporal y el troceado del BOE, el verificador (citas inventadas, recortadas o que solo copian el título), los filtros de datos personales e inyección con preguntas legítimas que no deben rechazarse, la búsqueda léxica con ñ y tildes, los modos de búsqueda, el grafo con un modelo falso (incluido el reintento sin filtro de norma), la API en streaming, la evaluación y el calendario. `uv run pytest`; con base de datos disponible: `RUN_INTEGRATION=1 uv run pytest`. La CI pasa ruff, comprueba que `requirements.lock` sigue a `uv.lock`, ejecuta las pruebas con PostgreSQL/pgvector y construye la imagen. Con la versión anterior, la consulta de vacaciones se probó contra el modelo local y devolvió el artículo 38 (`docs/validation.json`); falta repetirlo con esta.

## Observabilidad

```bash
docker compose -f observability/compose.yml up -d
```

![Traza de una consulta en Langfuse](docs/langfuse.png)

Langfuse: [localhost:3100](http://localhost:3100), cuenta local `demo@norma.local` / `NormaDemo2026!`. Configura las claves de demostración `pk-lf-norma-local-demo` y `sk-lf-norma-local-demo` en la API. Si esta corre en Docker, usa `LANGFUSE_BASE_URL=http://host.docker.internal:3100`. Se han recibido eventos reales mediante OpenTelemetry. Las trazas guardan el SHA-256 de la pregunta, su tamaño, la latencia y los tokens, pero no el texto. Ese hash no anonimiza: una pregunta corta se puede adivinar probando candidatos. El coste local se registra como cero de facturación de API y no incluye electricidad ni hardware. El proveedor remoto conserva el uso informado y su facturación depende de sus tarifas.

## Límites del sistema

La respuesta expone pasajes verificables y puede abstenerse; no resuelve por sí sola un caso jurídico. La consolidación del BOE es informativa y no tiene valor oficial. La selección por fecha no constituye un análisis completo de disposiciones transitorias o convenios no incluidos. El re-ranking es una combinación léxica y de posiciones, no un cross-encoder entrenado.

El filtro de datos personales se basa en patrones y puede no detectar nombres u otros datos sensibles. Los servicios se publican solo en localhost y la concurrencia del modelo está limitada; un servicio público necesitaría autenticación, límites por usuario y una revisión adicional. [Fuentes y licencias](NOTICE.md).

### Limitaciones conocidas

- **Verificador.** Comprueba que cada cita es literal, que está completa (empieza y acaba en un límite de frase o de apartado) y que no es solo el título del precepto. No comprueba que responda a la pregunta ni que no dependa de otro apartado, por ejemplo una excepción que viene después; por eso la interfaz muestra el párrafo entero con la cita resaltada. Comprobar el sentido exigiría un modelo de NLI o un LLM como juez.
- **Inyección.** La expresión regular solo frena fórmulas evidentes dirigidas al asistente («ignora tus instrucciones», «system prompt»). La defensa de verdad es el diseño: lo único que llega al usuario es texto del BOE que el verificador ha comprobado.
- **Texto completo.** Usa el diccionario `spanish` de PostgreSQL y ordena con `ts_rank_cd`, que no es BM25. Ese diccionario no quita la diéresis ni la ñ y reconoce algunos sufijos solo con tilde, así que una pregunta escrita sin tildes («jubilacion») casa peor que con ellas. Se resolvería aplicando `unaccent` en los dos lados.
- **Troceado.** Va por párrafos: los apartados cortos de una lista se unen al anterior, pero un apartado largo sigue separado de su frase introductoria. El contenido de las tablas (escalas y coeficientes de la LGSS) no se indexa.
- **Embeddings.** `nomic-embed-text` está entrenado sobre todo en inglés. El modelo, sus prefijos de tarea y la dimensión se configuran con `EMBEDDING_*`; para probar `bge-m3` hay que poner `EMBEDDING_DIMENSIONS=1024`, vaciar los prefijos y crear la base de nuevo.
- **Grafo.** El único bucle es repetir una vez la búsqueda sin filtro de norma cuando no queda ninguna cita.
- **Pendiente.** Repetir la evaluación y la prueba de humo con el modelo local, y grabar de nuevo `docs/demo.gif`, que muestra la interfaz anterior.
