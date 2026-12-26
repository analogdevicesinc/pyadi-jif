"""Kuiper Linux 2026_R1: the 62 JESD204 boot directories it ships.

One module per board family, each with an ``ENTRIES`` tuple. The registry
imports every module of this package; there is no list to keep.

The release is built from HDL commit ``4840c81f2`` and Linux commit
``4b2e305bc496`` (``version_<arch>.txt`` of the ``adi-<arch>-boot`` packages,
version 2026.1.0-1). Every file and line cited by a reference in this
package is at one of those two commits.

Project names and carrier names are those of the release's Supported
Projects table; a boot directory is the directory of the device tree below
``/boot``.
"""

RELEASE = "kuiper_2026_r1"
LINUX_COMMIT = "4b2e305bc496"
HDL_COMMIT = "4840c81f2"
