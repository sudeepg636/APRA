import modal

app = modal.App("apra-gpu-test")

# Modal builds this container image remotely.
# This uses the same CUDA-enabled PyTorch pattern shown in Modal's docs.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch")
)


@app.function(
    image=image,
    gpu="T4",          # Start with an NVIDIA T4 (16 GB VRAM).
    cpu=2,
    memory=4096,        # MiB
    timeout=600,
    scaledown_window=60,
)
def check_gpu():
    import torch

    if not torch.cuda.is_available():
        return {
            "cuda_available": False,
            "torch_version": torch.__version__,
            "error": "CUDA is not available in this container.",
        }

    props = torch.cuda.get_device_properties(0)

    # Small matrix multiplication verifies that the GPU can execute work.
    a = torch.randn((1024, 1024), device="cuda")
    b = torch.randn((1024, 1024), device="cuda")
    _ = a @ b
    torch.cuda.synchronize()

    return {
        "cuda_available": True,
        "gpu_name": props.name,
        "gpu_memory_gb": round(props.total_memory / (1024 ** 3), 2),
        "torch_version": torch.__version__,
        "test": "GPU matrix multiplication completed successfully",
    }


@app.local_entrypoint()
def main():
    result = check_gpu.remote()
    print("\n===== APRA MODAL GPU TEST =====")
    for key, value in result.items():
        print(f"{key}: {value}")
