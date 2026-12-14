#!/usr/bin/env python3
"""Run the linked-comparison browser smoke against an existing frontend build."""

import sys


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    from smoke_linked_model_comparison import main

    sys.exit(main())
