# JARVIS's offline brain: Ollama with the Gemma model baked into the image.
# After the one-time build (needs internet) it runs fully offline.
FROM ollama/ollama:latest

ARG MODEL=gemma3:4b
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_KEEP_ALIVE=30m \
    OLLAMA_MAX_LOADED_MODELS=1 \
    OLLAMA_NUM_PARALLEL=1

# start a temporary server, download the model into the image, done
RUN (ollama serve > /tmp/ollama.log 2>&1 &) \
    && until ollama list > /dev/null 2>&1; do sleep 1; done \
    && ollama pull "${MODEL}" \
    && ollama list

EXPOSE 11434
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ollama list > /dev/null || exit 1
# the base image's entrypoint is `ollama`; this starts the server
CMD ["serve"]
