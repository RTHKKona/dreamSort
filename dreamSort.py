#!/usr/bin/env python3
# launcher
# bug bug bug sahur
# blessed be the bug gods cease to infect my mod manager :Prayge:

import multiprocessing
import sys

if __name__ == "__main__":
    # arcBarber's trim/regrow pools spawn this exe again when frozen
    multiprocessing.freeze_support()
    from dreamsort.main import main
    sys.exit(main())
