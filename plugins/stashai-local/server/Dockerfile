# Model server for "Stash AI (local)". The model is not part of this repository: it is downloaded
# here once, from a fixed revision of the original author's space, and checked against its hash.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir onnxruntime==1.32.0 numpy==2.5.5 pillow==13.0.0
WORKDIR /app
ADD --checksum=sha256:816b51e331bb734aedc117b2e6e485843a6656e64469d7432552c5ba53fa1c08 --chmod=644 \
  https://huggingface.co/spaces/cc1234/stashtag_onnx/resolve/405e5142560cf62b40fff29bea25f7dd1a823e9f/stashtag_model.onnx model.onnx
COPY server.py .
USER 65534:65534
EXPOSE 7860
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:7860/', timeout=4)"]
CMD ["python", "server.py"]
