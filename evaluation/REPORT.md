# Evaluación reproducible

## Medición publicada (15-11-2026)

50 preguntas redactadas sobre los artículos 1 a 50 del Estatuto de los Trabajadores, cada una con su artículo de referencia. Modelo local `qwen3:4b`, recuperación híbrida PostgreSQL/pgvector y corpus del BOE. Resultado completo en `results-2026-11-15.json`.

| Configuración | Recuperación del artículo @6 | Citas literales válidas | Respuesta con artículo de referencia | Abstención |
| --- | ---: | ---: | ---: | ---: |
| Híbrida | 90,0 % | 97,4 % (74 de 76) | 84,0 % | 0,0 % |
| Con re-ranking | 94,0 % | 98,8 % (85 de 86) | 92,0 % | 0,0 % |

**El verificador no es una configuración más.** En aquella medición aparecía una tercera fila, «con verificador», con un 100 % de citas válidas, pero se calculaba a partir de la fila con re-ranking quitando las citas que el verificador rechaza: el 100 % se cumple por definición. Lo que sí se puede medir es su efecto: **descartó 1 cita de 86 y provocó 1 abstención en 50 preguntas** (la 50).

Esa medición es anterior a estos cambios, que la dejan desfasada:

- el troceado perdía los encabezados de 25 caracteres o menos y los artículos *bis*, y dejaba fuera las disposiciones; además, 480 pasajes eran solo el encabezado del artículo;
- la búsqueda léxica quitaba la ñ, la diéresis y las tildes de la consulta, pero no del contenido indexado, así que «años», «antigüedad» o «jubilación» no casaban;
- el verificador aceptaba una cita recortada que cambia el sentido («la duración será inferior a treinta días naturales.», sacada de «En ningún caso la duración…») y un encabezado como evidencia;
- el acierto no comprobaba la norma de la cita: un artículo 38 de otra ley contaba.

Otros límites de aquella medición: n = 50 (la mejora del re-ranking son 2 preguntas en recuperación y 4 en respuesta), una sola ley, preguntas parecidas a los títulos de los artículos, pesos y palabras vacías ajustados con las mismas preguntas, y tiempos acumulados entre variantes.

## Evaluación actual (pendiente de ejecutar)

`run.py` ya está preparado para medirlo mejor:

| Qué | Cómo |
| --- | --- |
| Configuraciones | Solo vectores, solo texto completo, híbrida (RRF) e híbrida con re-ranking, con el mismo plan de búsqueda para todas. |
| Conjuntos | **Ajuste**: las 50 preguntas del ET, con las que se fijaron los pesos. **Prueba**: 22 preguntas de la LPRL y la LGSS redactadas como las haría un trabajador, y 10 preguntas fuera del corpus. Ninguna de prueba se ha usado para ajustar nada. |
| Recuperación @6 | El artículo y la norma esperados están entre los seis pasajes. |
| Citas literales válidas | Citas propuestas por el modelo que pasan el verificador (literales, completas y que no son solo el título), sobre las propuestas. |
| Respuesta con artículo de referencia | Alguna cita verificada es del artículo y la norma esperados: lo que vería el usuario. |
| Efecto del verificador | Citas que descarta y abstenciones que provoca, en lugar de una precisión que valdría 100 % por definición. |
| Fuera del corpus | Tasa de abstención: aquí lo correcto es decir «no lo sé». |
| Tiempo | Mediana por configuración, medida por separado; el plan se guarda aparte. |

Cada fila de `results.json` guarda las citas aceptadas y las descartadas con el motivo, para poder auditarlas.

Las comprobaciones son deterministas y literales. No equivalen a una evaluación semántica de fidelidad jurídica por expertos, no se ha usado un LLM como juez y no se presentan como RAGAS. Una respuesta puede citar otro artículo igual de pertinente y no puntuar.

Repetir, con PostgreSQL y Ollama en marcha y el corpus indexado: `PYTHONPATH=. python evaluation/run.py`. Escribe `results.json`, que también permite reanudar una ejecución cortada; con `--output` se elige otro fichero.
