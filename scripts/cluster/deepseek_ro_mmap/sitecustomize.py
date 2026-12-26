# Loaded through PYTHONPATH by deepseek_serve.sbatch only (every vLLM process imports it at start-up).
# Leonardo's compute nodes use strict overcommit: vm.overcommit_memory=2, CommitLimit = 50 % of RAM = 263 GB.
# safetensors opens each checkpoint file with torch.UntypedStorage.from_file(path, shared=False, nbytes): a
# writable MAP_PRIVATE mapping whose full size is charged to the commit limit in every worker. For DeepSeek
# V4.1 Flash's 101 GB Engram-table files, four workers charge ~400 GB and the mmap fails with ENOMEM
# (job 106212). Mapping the file read-only and shared charges nothing. The checkpoint can never be changed
# through it: a write into such a tensor faults instead of silently copying.
import mmap
import warnings

import torch

_orig_from_file = torch.UntypedStorage.from_file


def _ro_from_file(filename, shared=False, nbytes=0, *args, **kwargs):
    if shared or args or kwargs:
        return _orig_from_file(filename, shared, nbytes, *args, **kwargs)
    with open(filename, "rb") as f:
        mm = mmap.mmap(f.fileno(), int(nbytes or 0), access=mmap.ACCESS_READ)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)   # "buffer is not writable"
        t = torch.frombuffer(mm, dtype=torch.uint8)
    return t.untyped_storage()


torch.UntypedStorage.from_file = staticmethod(_ro_from_file)
