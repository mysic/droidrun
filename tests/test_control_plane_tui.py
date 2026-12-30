from droidrun.cli.tui.control_plane_app import _model_table_rows


def test_model_table_rows_render_canonical_model_artifacts() -> None:
    artifact = {
        "app_id": "douyin",
        "aspect_bucket": "portrait_416x896",
        "model_id": "douyin__portrait_416x896",
        "version": "2.3.0",
        "runtime": "onnxruntime",
        "uri": "https://packages.example.test/douyin.zip",
        "sha256": "c" * 64,
        "size_bytes": 3_000_000,
        "input_width": 416,
        "input_height": 896,
        "package_format": "vision-zip-v1",
        "compatibility": {
            "platforms": ["android"],
            "aspect_ratio_min_ppm": 455000,
            "aspect_ratio_max_ppm": 473000,
        },
    }

    assert _model_table_rows([artifact]) == [
        (
            "douyin__portrait_416x896",
            "2.3.0",
            "douyin",
            "portrait_416x896",
            "onnxruntime",
            "cccccccccccc…",
            "https://packages.example.test/douyin.zip",
        )
    ]
