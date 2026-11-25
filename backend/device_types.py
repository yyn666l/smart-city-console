ELECTRIC_PATROL = '电动车巡查'
LEGACY_PATROL = '手机巡查'

SECTIONS = (
    {'id': 'fixed-camera', 'label': '固定摄像头', 'types': ['固定摄像头']},
    {'id': 'vehicle-collection', 'label': '车载采集', 'types': ['车载采集']},
    {'id': 'electric-patrol', 'label': ELECTRIC_PATROL, 'types': [ELECTRIC_PATROL]},
)


def normalize(device_type):
    return ELECTRIC_PATROL if device_type == LEGACY_PATROL else device_type

