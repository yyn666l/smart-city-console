ELECTRIC_PATROL = '电动车巡查'
LEGACY_PATROL = '手机巡查'

SECTIONS = (
    {'id': 'stationary-vehicle', 'label': '固定摄像头与车载采集', 'types': ['固定摄像头', '车载采集']},
    {'id': 'electric-patrol', 'label': ELECTRIC_PATROL, 'types': [ELECTRIC_PATROL]},
)


def normalize(device_type):
    return ELECTRIC_PATROL if device_type == LEGACY_PATROL else device_type

