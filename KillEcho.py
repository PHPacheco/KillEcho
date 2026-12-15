import os


# Numerical libraries otherwise create one large workspace per logical CPU.
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

from killecho.ui import run_app


if __name__ == "__main__":
    run_app()
