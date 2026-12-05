"""Solve an AD9371 TES profile with AD9528 and a Xilinx ZCU102 FPGA.

Usage: python examples/ad9371_example.py path/to/ad9371_profile.txt
The profile configures RX, observation RX, and TX rates. JESD framing is
specified separately to match the FPGA design.
"""

import argparse

from rich import print

import adijif


def main(argv: list[str] | None = None) -> None:
    """Load the requested TES profile and print its solved configuration."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", help="AD9371 version-0 TES profile file")
    args = parser.parse_args(argv)

    system = adijif.system("ad9371", "ad9528", "xilinx", vcxo=122_880_000)
    system.clock.m1 = 3
    system.clock.use_vcxo_doubler = True
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.force_qpll = True
    system.converter.apply_profile_settings(
        args.profile,
        rx_jesd={"M": 4, "L": 2, "S": 1, "Np": 16},
        obs_jesd={"M": 2, "L": 2, "S": 1, "Np": 16},
        tx_jesd={"M": 4, "L": 4, "S": 1, "Np": 16},
    )
    print(system.solve())


if __name__ == "__main__":
    main()
