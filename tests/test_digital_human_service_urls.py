from services.digital_human_service import _public_url, get_data_dir


def test_digital_human_data_files_use_data_mount_urls():
    path = get_data_dir() / "digital_human" / "avatars" / "host.png"

    assert _public_url(path) == "/data/digital_human/avatars/host.png"
