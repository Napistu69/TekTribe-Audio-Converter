"""TekTribe Color Doctrine palette for the UI.

Source: FND-004 Color Doctrine v1.4 (Oracle: TekTribe_Foundations/TekTribe Color
Doctrine - Spectral Perception & The Frequency of Spirit.md). Deep emerald-forest
ground paired with living emerald-teal / bioluminescent accents and warm gold /
amber / copper highlights.

Excluded by doctrine (Synthetic tier): magenta, ultraviolet purple, chrome,
electric ice-blue, glitch patterns. Nothing below sits in those bands.
"""

VOID = "#05120D"          # deep forest-emerald, window background
VOID_PANEL = "#0A1D15"    # dark emerald-pine panels
VOID_RAISED = "#10281E"   # inputs, list rows
VOID_LINE = "#1E4233"     # emerald-moss hairline borders
VOID_HOVER = "#163528"

TEAL = "#1FB88A"          # living emerald-teal, active controls and selection
TEAL_DIM = "#11664C"
CYAN = "#3CE0B8"          # bioluminescent emerald-cyan, status and focus rings
ICE = "#C8F5E6"           # soft seafoam highlight

GOLD = "#D9A441"          # warm gold, primary action
GOLD_HOVER = "#E8B85A"
AMBER = "#E08A2E"         # low-sun amber, warnings / missing states
COPPER = "#B8733A"        # patina copper accent

TEXT = "#E8F2ED"          # crisp light text
TEXT_MUTED = "#8AA89B"    # sage-muted secondary text
TEXT_ON_GOLD = "#140E04"

OK = TEAL
WARN = AMBER
ERROR = "#D2603A"         # burnt copper-red, stays warm, never magenta

PALETTE = {
    "void": VOID, "void_panel": VOID_PANEL, "void_raised": VOID_RAISED,
    "void_line": VOID_LINE, "teal": TEAL, "cyan": CYAN, "ice": ICE,
    "gold": GOLD, "amber": AMBER, "copper": COPPER, "text": TEXT,
    "text_muted": TEXT_MUTED, "error": ERROR,
}
