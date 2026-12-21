# Seguimiento de la PR #7 de diarización

La [PR #7](https://github.com/sudebaker/textFlow/pull/7) se integró en `main` en `44d70a4`. Los siguientes puntos se aplazaron para una revisión posterior.

- [ ] **Qwen3-ASR puede perder texto cuando la alineación queda incompleta.** Retomar el [seguimiento de la PR #6](PR-6-AUDIO-FOLLOW-UP.md). Si hay transcripción pero faltan tiempos, conservar el texto donde el contrato lo permita o devolver un error explícito cuando la atribución por palabra no sea fiable. Verificar alineación completa, ausente y parcial.
- [ ] **Permisos del almacén de artefactos.** Audio e imagen pueden crear directorios como root en los que embeddings, que se ejecuta como `app`, no puede escribir. Alinear los permisos de escritura entre workers y contemplar volúmenes existentes. Validar un trabajo de audio con diarización, entidades y embeddings tanto en un volumen nuevo como en uno con directorios creados por root.
- [ ] **Tiempos de chunks al dividir un segmento largo.** Actualmente las piezas heredan el intervalo completo del segmento. Definir el contrato de `start` y `end` para ese caso y comprobar tiempos, offsets y hablantes con un segmento que supere `AUDIO_CHUNK_MAX_CHARS`.
- [ ] **Instalación sin conexión.** Hacer que la creación del paquete y el instalador utilicen la misma configuración y las mismas etiquetas de imagen. Validar la instalación del paquete GPU en un entorno limpio sin red y comprobar que Compose reutiliza las imágenes cargadas.
- [ ] **Calidad de pyannote con más de ocho hablantes.** La prueba que fuerza nueve hablantes en una entrevista verifica el enrutado al motor. Medir la diarización con un audio real de más de ocho voces y anotaciones de referencia.
