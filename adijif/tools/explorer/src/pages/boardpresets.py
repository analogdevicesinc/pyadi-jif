"""Board Presets page: what a release ships for a board, against a solve."""

from typing import Any, Iterable, Optional

import streamlit as st

from adijif import boards

from ..utils import Page, get_diagram_theme
from .helpers.boards import (
    draw_solution,
    escape_markdown,
    path_reasons,
    report_table,
    undeclared_gaps,
    verdict_summary,
)

_STATUS_TEXT = {
    "ready": "the preset builds, and its reference declares no gap",
    "partial": "the preset builds, but not every value of its reference is"
    " reproduced",
    "blocked": "adijif cannot build this preset yet",
}

# Wide enough for "outputs.<label>.<role>.<value>", which ends in the part
# that tells the rate and the divider of an output apart
_COLUMN_WIDTHS = {
    "Value": st.column_config.Column(width=330),
    "Reference": st.column_config.Column(width=165),
    "Solved": st.column_config.Column(width=165),
    "Verdict": st.column_config.Column(width=85),
    "Source": st.column_config.Column(width=70),
    "Read from": st.column_config.Column(width=420),
}


def _bullets(items: Any) -> str:
    """Write plain sentences as a Markdown list.

    Args:
        items: Sentences of the board data.

    Returns:
        str: One bullet per sentence.
    """
    return "\n".join(f"- {escape_markdown(item)}" for item in items)


def _opens_at(groups: Iterable[Iterable[Any]]) -> int:
    """Pick the option a selector opens on.

    Args:
        groups: The presets below each option.

    Returns:
        int: Index of the first option with a preset that builds, 0 when
        there is none.
    """
    for index, presets in enumerate(groups):
        if any(not preset.blockers for preset in presets):
            return index
    return 0


class BoardPresets(Page):
    """Read-only view of the named boards."""

    name = "Board Presets"
    tagline = (
        "Evaluation boards as a release ships them: status, and the "
        "reference configuration against the solved one."
    )
    help_text = (
        "A preset is a board on a carrier in one variant. Pick one to see "
        "whether adijif can build it.\n\n"
        "- **ready**: the preset builds, and its reference declares no "
        "gap.\n"
        "- **partial**: the preset builds, but not every value of its "
        "reference is reproduced. The page lists the values that are known "
        "to differ or that are not modelled.\n"
        "- **blocked**: the preset does not build, and the page lists what "
        "is missing.\n\n"
        "The reference values come from device trees, HDL build parameters "
        "and driver source. Nothing was checked on hardware.\n\n"
        "This page changes nothing. Use `adijif.boards` in Python to "
        "override a setting or to let the solver choose the clock tree."
    )

    def __init__(self, state: Optional[object]) -> None:
        """Initialize the page.

        Args:
            state: Application state object.
        """
        self.state = state

    def write(self) -> None:
        """Render the page."""
        self.header()
        preset = self._select()
        self._describe(preset)
        if preset.blockers:
            self.section("Blockers")
            st.markdown(_bullets(preset.blockers))
            return
        self._solve(preset)

    def _select(self) -> Any:
        """Render the selectors.

        Returns:
            adijif.boards.Preset: The selected preset.
        """
        by_board: dict[str, dict[str, dict[str, Any]]] = {}
        for preset in boards.list_presets():
            carriers = by_board.setdefault(preset.board.name, {})
            carriers.setdefault(preset.carrier, {})[preset.variant] = preset

        # Each selector opens on something to look at: the first option with
        # a preset that builds
        columns = st.columns(3)
        board = columns[0].selectbox(
            "Board",
            list(by_board),
            index=_opens_at(
                [
                    preset
                    for presets in carriers.values()
                    for preset in presets.values()
                ]
                for carriers in by_board.values()
            ),
            format_func=lambda name: f"{boards.get_board(name).title} ({name})",
            key="boards_board_select",
        )
        # The key holds the choice above it, so a selector starts over when
        # its options change
        carriers = by_board[board]
        carrier = columns[1].selectbox(
            "Carrier",
            list(carriers),
            index=_opens_at(presets.values() for presets in carriers.values()),
            format_func=str.upper,
            key=f"boards_carrier_select_{board}",
        )
        variants = carriers[carrier]
        variant = columns[2].selectbox(
            "Variant",
            list(variants),
            index=_opens_at([preset] for preset in variants.values()),
            key=f"boards_variant_select_{board}_{carrier}",
        )
        return variants[variant]

    def _describe(self, preset: Any) -> None:
        """Render the status and the identity of a preset.

        Args:
            preset: The selected preset.
        """
        text = f"**{preset.status}**: {_STATUS_TEXT[preset.status]}."
        if preset.status == "ready":
            st.success(text)
        elif preset.status == "partial":
            st.warning(text)
        else:
            st.error(text)
        if preset.provisional:
            st.warning(
                f"The limits of carrier {preset.carrier} are not confirmed,"
                " so the result is provisional."
            )
        spec = preset.board
        facts = []
        if preset.entry is not None:
            facts.append(f"Boot directory: `{preset.entry.boot_dir}`")
            facts.append(f"Release: `{preset.entry.release}`")
        if spec.hdl_project:
            facts.append(f"HDL project: `projects/{spec.hdl_project}`")
        parts = ", ".join(f"`{slot.part}`" for slot in preset.converters)
        if parts:
            facts.append(f"Converters: {parts}")
        if spec.clock is not None:
            facts.append(f"Clock: `{spec.clock.part}`")
        if spec.notes:
            facts.append(f"Note: {escape_markdown(spec.notes)}")
        st.markdown("\n".join(f"- {fact}" for fact in facts))

    def _solve(self, preset: Any) -> None:
        """Solve a preset and render the comparison and the diagram.

        Args:
            preset: A preset that is not blocked.
        """
        solution = None
        report = None
        try:
            with st.spinner("Solving"):
                solution = boards.solve_preset(preset)
            report = solution.report
        except boards.ReferenceMismatch as error:
            report = error.report
            st.error(
                "Solved values that do not reproduce the reference:"
                f" {len(error.rows)}. The table marks them as mismatch."
            )
        except Exception as error:  # noqa: BLE001 -- solver raises bare Exception
            st.error(
                "The preset could not be solved: " + escape_markdown(str(error))
            )

        if report is not None:
            if preset.reference is None:
                st.info(
                    "The preset is not an entry of a release, so there is"
                    " nothing to compare it with."
                )
            else:
                self._compare(preset, report)
        if solution is None:
            return
        self.section("Diagram")
        diagram = draw_solution(solution, get_diagram_theme())
        if diagram:
            st.image(diagram, width="stretch")
        else:
            st.info(
                "No diagram for this preset: the drawing code does not"
                " support its system yet. The table above is not affected."
            )

    def _compare(self, preset: Any, report: Any) -> None:
        """Render the reference next to the solution.

        Args:
            preset: The solved preset, which has a reference.
            report: Report of the solved preset.
        """
        reference = preset.reference
        self.section("Reference and solution")
        st.caption(
            f"{verdict_summary(report)}. Solved with the transceiver, clock"
            " chip, converter PLL and clock rate settings of the release"
            " pinned. A reported"
            " value is shown and not compared. A design value is one the"
            " model repeats from the preset and does not work out."
        )
        st.dataframe(
            report_table(report, reference),
            hide_index=True,
            width="stretch",
            height=560,
            column_config=_COLUMN_WIDTHS,
        )
        if reference.waived or report.deviations:
            self.section("Known differences")
            st.markdown(
                _bullets(
                    [
                        *path_reasons(reference.waived),
                        *(
                            f"{item.key} is set to {item.value}: {item.reason}"
                            for item in report.deviations
                        ),
                    ]
                )
            )
        if reference.not_modelled:
            self.section("Not modelled")
            st.markdown(_bullets(path_reasons(reference.not_modelled)))
        missing = undeclared_gaps(preset)
        if missing:
            self.section("Not compared")
            st.markdown(_bullets(path_reasons(missing)))
        if reference.conflicts:
            with st.expander("Where the sources disagree"):
                st.markdown(
                    _bullets(
                        f"{conflict.path}: "
                        + ", ".join(
                            f"{source} says {value}"
                            for source, value in conflict.values.items()
                        )
                        + f". Used: {conflict.chosen}. {conflict.note}"
                        for conflict in reference.conflicts
                    )
                )
