"""AD9084 Datapath Description Class."""

import copy


class ad9084_dp_rx:
    """AD9084 RX Data Path Configuration."""

    cddc_enabled = [True, True, True, True]
    cddc_decimations = [1, 1, 1, 1]
    cddc_decimations_available = [1, 2, 3, 4, 6, 12]
    cddc_nco_frequencies = [0, 0, 0, 0]
    cddc_nco_phases = [0, 0, 0, 0]

    fddc_enabled = [False, False, False, False, False, False, False, False]
    fddc_decimations = [1, 1, 1, 1, 1, 1, 1, 1]
    fddc_decimations_available = [1, 2, 4, 8, 16, 32, 64]
    fddc_nco_frequencies = [0, 0, 0, 0, 0, 0, 0, 0]
    fddc_nco_phases = [0, 0, 0, 0, 0, 0, 0, 0]

    fddc_source = [1, 1, 2, 2, 3, 3, 4, 4]

    def __init__(self) -> None:
        """Initialize mutable datapath settings for this instance."""
        for name in (
            "cddc_enabled",
            "cddc_decimations",
            "cddc_nco_frequencies",
            "cddc_nco_phases",
            "fddc_enabled",
            "fddc_decimations",
            "fddc_nco_frequencies",
            "fddc_nco_phases",
            "fddc_source",
        ):
            setattr(self, name, list(getattr(type(self), name)))

    def get_config(self) -> dict:
        """Get the datapath configuration for the AD9084 RX.

        Returns:
            dict: datapath configuration
        """
        datapath = {}
        datapath["cddc"] = {}
        datapath["cddc"]["enabled"] = self.cddc_enabled
        datapath["cddc"]["decimations"] = self.cddc_decimations
        datapath["cddc"]["nco_frequencies"] = self.cddc_nco_frequencies
        datapath["cddc"]["nco_phases"] = self.cddc_nco_phases

        datapath["fddc"] = {}
        datapath["fddc"]["enabled"] = self.fddc_enabled
        datapath["fddc"]["decimations"] = self.fddc_decimations
        datapath["fddc"]["nco_frequencies"] = self.fddc_nco_frequencies
        datapath["fddc"]["nco_phases"] = self.fddc_nco_phases
        datapath["fddc"]["source"] = self.fddc_source

        return copy.deepcopy(datapath)

    @property
    def decimation_overall(self) -> int:
        """Minimum Overall Decimation factor.

        Raises:
            Exception: No FDDC or CDDC enabled
            Exception: Enabled FDDC's source CDDC not enabled

        Returns:
            int: minimum overall decimation factor
        """
        if (not any(self.fddc_enabled)) and (not any(self.cddc_enabled)):
            raise Exception("No FDDCs or CDDCs enabled")

        if any(self.fddc_enabled):
            min_dec = -1
            for i, fdec in enumerate(self.fddc_decimations):
                if self.fddc_enabled[i]:
                    cddc = self.fddc_source[i]
                    if not self.cddc_enabled[cddc - 1]:
                        raise Exception(
                            f"Source CDDC {cddc} not enabled for FDDC {i}"
                        )
                    cdec = self.cddc_decimations[cddc - 1]
                    if (cdec * fdec < min_dec) or min_dec == -1:
                        min_dec = cdec * fdec
        else:
            min_dec = -1
            for i, cdec in enumerate(self.cddc_decimations):
                if self.cddc_enabled[i] and (min_dec == -1 or cdec < min_dec):
                    min_dec = cdec

        return min_dec


class ad9084_dp_tx:
    """AD9084 TX Data Path Configuration."""

    cduc_enabled = [True, True, True, True]
    cduc_interpolation = 1
    cduc_interpolation_available = [1, 2, 3, 4, 6, 8, 12]
    cduc_nco_frequencies = [0, 0, 0, 0]
    cduc_nco_phases = [0, 0, 0, 0]

    fduc_enabled = [False, False, False, False, False, False, False, False]
    fduc_interpolation = 1
    fduc_interpolation_available = [1, 2, 4, 8, 16, 32, 64]
    fduc_nco_frequencies = [0, 0, 0, 0, 0, 0, 0, 0]
    fduc_nco_phases = [0, 0, 0, 0, 0, 0, 0, 0]

    cduc_sources = [[1], [1], [3], [3]]
    # fduc_source[i] maps FDUC i (0-indexed) to its parent CDUC (1-indexed).
    # 0 is no CDUC, for a FDUC that is off.
    fduc_source = [1, 1, 2, 2, 3, 3, 4, 4]

    def __init__(self) -> None:
        """Initialize mutable datapath settings for this instance."""
        for name in (
            "cduc_enabled",
            "cduc_nco_frequencies",
            "cduc_nco_phases",
            "fduc_enabled",
            "fduc_nco_frequencies",
            "fduc_nco_phases",
            "fduc_source",
        ):
            setattr(self, name, list(getattr(type(self), name)))
        self.cduc_sources = [list(source) for source in type(self).cduc_sources]

    @property
    def interpolation_overall(self) -> int:
        """Calculate the overall interpolation factor.

        Raises:
            Exception: No FDUC or CDUC enabled
            Exception: Enabled FDUC's source CDUC not enabled
            ValueError: Enabled FDUC without a source CDUC

        Returns:
            int: Overall interpolation factor
        """
        if (not any(self.fduc_enabled)) and (not any(self.cduc_enabled)):
            raise Exception("No FDUCs or CDUCS enabled")

        if any(self.fduc_enabled):
            overall_interp = -1
            for i, fduc in enumerate(self.fduc_enabled):
                if fduc:
                    cducs = [self.fduc_source[i]]
                    for cduc in cducs:
                        if cduc < 1:
                            raise ValueError(
                                f"FDUC {i} is enabled and its fduc_source is"
                                f" {cduc}. CDUCs count from 1"
                            )
                        if not self.cduc_enabled[cduc - 1]:
                            raise Exception(
                                f"Source CDUC {cduc} not enabled for FDUC {i}"
                            )
                        interp = (
                            self.cduc_interpolation * self.fduc_interpolation
                        )
                        if (interp < overall_interp) or overall_interp == -1:
                            overall_interp = interp
        else:
            overall_interp = min(
                [
                    self.cduc_interpolation
                    for i, cduc in enumerate(self.cduc_enabled)
                    if cduc
                ]
            )

        return overall_interp

    @property
    def decimation_overall(self) -> int:
        """Alias for interpolation_overall for interface compatibility with RX datapath.

        Returns:
            int: Overall interpolation factor (same as interpolation_overall)
        """
        return self.interpolation_overall

    def get_config(self) -> dict:
        """Get the datapath configuration for the AD9084 TX.

        Returns:
            dict: Datapath configuration
        """
        datapath = {}
        datapath["cduc"] = {}
        datapath["cduc"]["enabled"] = self.cduc_enabled
        datapath["cduc"]["interpolation"] = self.cduc_interpolation
        datapath["cduc"]["nco_frequencies"] = self.cduc_nco_frequencies
        datapath["cduc"]["nco_phases"] = self.cduc_nco_phases
        datapath["cduc"]["sources"] = self.cduc_sources

        datapath["fduc"] = {}
        datapath["fduc"]["enabled"] = self.fduc_enabled
        datapath["fduc"]["interpolation"] = self.fduc_interpolation
        datapath["fduc"]["nco_frequencies"] = self.fduc_nco_frequencies
        datapath["fduc"]["nco_phases"] = self.fduc_nco_phases
        datapath["fduc"]["sources"] = self.fduc_source

        return copy.deepcopy(datapath)
