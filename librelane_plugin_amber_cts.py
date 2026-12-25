"""Project plugin for Amber: OpenROAD.CTS with `-no_insertion_delay`."""
import os

from librelane.steps import Step
from librelane.steps.openroad import CTS


@Step.factory.register()
class CTSNoInsertionDelay(CTS):
    """OpenROAD.CTS with `-no_insertion_delay` (no LibreLane variable exists for it)."""

    id = "Project.CTSNoInsertionDelay"
    name = "Clock Tree Synthesis (no macro insertion delay)"

    def get_script_path(self):
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "src", "pnr", "cts_noid.tcl")
