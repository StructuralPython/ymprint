"""Variables a snippet uses without defining: a beam's numbers and results."""
VARS = {
    "member_name": "B01",
    "phi": 0.9,
    "f_y": 350,
    "Z_x": 610_000,
    "A_w": 2_170,
    "w_f": 10.5,
    "L": 6.0,
    # Results the docs elide with "...":
    "Mr_B02": 245.1,
    "M_r": 192.2,
    "V_r": 412.0,
    "beam": {"span": 6.0, "load": 12.5},
    "utilizations": {
        "B01": {"DCR": 0.82},
        "B02": {"DCR": 0.97},
        "B03": {"DCR": 1.04},
    },
}
