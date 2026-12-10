"""Used by the installer: exit 0 if PyTorch can really run on the NVIDIA card, else 1."""
import sys

try:
    import torch

    if not torch.cuda.is_available():
        print("PyTorch does not see a usable NVIDIA card.")
        sys.exit(1)
    x = (torch.ones(8, device="cuda") * 2).sum().item()  # fails on cards this build doesn't support
    assert x == 16
    print(f"Graphics card OK: {torch.cuda.get_device_name(0)} (torch {torch.__version__})")
    sys.exit(0)
except Exception as e:  # noqa: BLE001
    print(f"Graphics card check failed: {e}")
    sys.exit(1)
