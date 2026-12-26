# 20261216_1511_deepseek_planner

- Description: DeepSeek V4.1 Flash as the planner LLM on Leonardo (vLLM 0.35, 3 nodes, Engram on host RAM); compare with
  Qwen3.5-9B on the planner set. Asked by the user (professor's suggestion), the detector pipeline paused meanwhile.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_1511_deepseek_planner`; server runs in
  `experiments/planner_<jobid>/` (`node.sh`, `vllm_node<N>.log`, `stage_files_node<N>.txt`, `stacks_node<N>.txt`)
- Started: 2026-12-16 15:11
- Model: `deepseek-ai/DeepSeek-V4.1-Flash` (1017 checkpoint, MIT), 552B-total / 16B-active MoE + 196B Engram n-gram
  tables; 476 GiB on disk (FP8 dense, FP4 experts, FP8 Engram). Used frozen, few-shot, with the same prompt and
  checks as Qwen (`src/vinepilot`); `enable_thinking: false` in `llm.py` maps to its "chat" (non-thinking) mode.

## Setup (all scripts in `scripts/cluster/`)

| step | script / job | result |
|---|---|---|
| venv | `setup_deepseek_env.sbatch`, job 99558 | vLLM 0.35.0, torch 2.14.0+cu130; `DeepseekV41ForCausalLM` registered |
| driver | `deepseek_gpu_check.sbatch`, jobs 100577, 100886 | CUDA 13 fails on the R535 driver ("driver too old"); with `tools/cuda-compat/cuda-compat-13-0-*` cuBLAS, Triton JIT and vLLM import pass on an A100 |
| weights | `download_deepseek.sbatch`, job 100704 (99559 failed: `--exclude` syntax) | 48/48 files, 476 GiB, ~6 min |
| server | `deepseek_serve.sbatch` | see tries below |

## Server tries

1. **101141** (2 nodes, TP4 x PP2): 3 of 4 workers on node 2 never started; init timed out after 10 min.
2. **102390**: `AssertionError: Executable was changed during NUMA binding context`. vLLM 0.35's automatic NUMA
   binding starts workers in parallel threads and races on multiprocessing's spawn executable (also the cause of
   try 1). Fixed with `--no-numa-bind`.
3. **102545**: started, but weight loading from Lustre ran at ~25 MB/s per worker (lazy mmap reads): hours.
4. **104811**: pre-reading the files into the page cache first (3.4 GB/s with `dd`) did not help: the Lustre client
   keeps only ~37 GB cached, so the pages were gone again.
5. **106212**: layer files staged in `/dev/shm` (159 GB per node in 40 s); node 2 loaded its half in 258 s
   (37 GiB per GPU). Node 1 failed: `unable to mmap 101535150936 bytes ... Cannot allocate memory`.
   Cause: the compute nodes use strict overcommit (`vm.overcommit_memory=2`, CommitLimit 263 GB = 50 % of RAM).
   safetensors maps every file with `torch.UntypedStorage.from_file(shared=False)` = writable MAP_PRIVATE, which
   charges the whole 101 GB Engram file to that limit in each of the 4 workers, on top of the pinned Engram tables
   (~95 GiB per table) and `/dev/shm`. This would have failed without `/dev/shm` too.
6. **106815** (3 nodes, TP4 x PP3, layers 14,14,12): fixes for 5.
   - `deepseek_ro_mmap/sitecustomize.py` (on PYTHONPATH of the server only) makes those mmaps read-only and
     shared: no commit charge, and the checkpoint can never be written through them. Tested: identical tensors.
   - The 14,14,12 split puts Engram layers 1 and 14 on different nodes. Per node: ≤ 1 pinned table (~101 GB) plus
     ≤ 106 GB staged in `/dev/shm`.
   - MTP and vision files are not staged (not loaded).

- Result / metrics:
- Conclusion:
