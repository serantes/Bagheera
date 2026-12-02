import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
import numpy as np
import pytest
from unittest.mock import MagicMock, patch
from PIL import Image

from bagheeraview.core import constants, imagecontroller, modeldownload, personrecognition
from bagheeraview.core.imagecontroller import (
    ImageController,
    _get_mediapipe,
    _load_mp_image
)


def test_startup_does_not_import_optional_recognition_or_similarity_libraries():
    source_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = dict(os.environ, PYTHONPATH=source_dir, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", """
import builtins
import importlib.machinery
import importlib.util

original_find_spec = importlib.util.find_spec
optional = {'mediapipe', 'face_recognition', 'face_recognition_models', 'faiss'}
def find_spec(name, *args, **kwargs):
    if name in optional:
        return importlib.machinery.ModuleSpec(name, None, is_package=True)
    return original_find_spec(name, *args, **kwargs)
importlib.util.find_spec = find_spec

original_import = builtins.__import__
attempts = []
def checked_import(name, *args, **kwargs):
    if name.split('.')[0] in optional:
        attempts.append(name)
        raise ImportError('optional dependency should be loaded on use')
    return original_import(name, *args, **kwargs)
builtins.__import__ = checked_import
import bagheeraview.core.app
assert not attempts, attempts
"""], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_face_recognition_is_loaded_on_first_use(monkeypatch, tmp_path):
    module = MagicMock()
    module.face_encodings.return_value = [np.array([0.25, 0.5])]
    loader = MagicMock(return_value=module)
    monkeypatch.setattr(personrecognition, "HAVE_FACE_RECOGNITION", True)
    monkeypatch.setattr(personrecognition, "_face_recognition_checked", False)
    monkeypatch.setattr(personrecognition, "_face_recognition_module", None)
    monkeypatch.setattr(personrecognition, "_import_face_recognition", loader)
    path = tmp_path / "face.png"
    Image.new("RGB", (20, 20)).save(path)

    assert not loader.called
    for _ in range(2):
        assert personrecognition.extract_face_encoding(
            str(path), {"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}) == [0.25, 0.5]
    loader.assert_called_once_with()
    assert module.face_encodings.call_count == 2


def test_unusable_face_recognition_logs_and_uses_fallback(monkeypatch, tmp_path, caplog):
    import builtins

    original_import = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name == "face_recognition":
            raise ImportError("broken face engine")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(constants.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(builtins, "__import__", broken_import)
    monkeypatch.setattr(personrecognition, "HAVE_FACE_RECOGNITION", True)
    monkeypatch.setattr(personrecognition, "_face_recognition_checked", False)
    monkeypatch.setattr(personrecognition, "_face_recognition_module", None)
    path = tmp_path / "face.png"
    Image.new("RGB", (20, 20)).save(path)

    result = personrecognition.extract_face_encoding(
        str(path), {"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5})

    assert len(result) == personrecognition.FALLBACK_FEATURE_SIZE ** 2
    assert "broken face engine" in caplog.text


def test_unusable_face_recognition_reports_error_to_detector(monkeypatch):
    monkeypatch.setattr(imagecontroller, "_face_recognition_module", None)
    monkeypatch.delitem(sys.modules, "face_recognition", raising=False)
    monkeypatch.setattr(imagecontroller, "_load_face_recognition", lambda: None)

    with pytest.raises(ImportError, match="unavailable or unusable"):
        imagecontroller._get_face_recognition()


def test_face_detector_uses_loader_even_when_module_is_being_imported(monkeypatch):
    partial_module = MagicMock()
    complete_module = MagicMock()
    loader = MagicMock(return_value=complete_module)
    monkeypatch.setitem(sys.modules, "face_recognition", partial_module)
    monkeypatch.setattr(imagecontroller, "_face_recognition_module", None)
    monkeypatch.setattr(imagecontroller, "_load_face_recognition", loader)

    assert imagecontroller._get_face_recognition() is complete_module
    loader.assert_called_once_with()


def test_mediapipe_failed_import_does_not_leave_partial_cache(monkeypatch):
    import builtins

    monkeypatch.setattr(imagecontroller, "_mediapipe_module", None)
    monkeypatch.setattr(imagecontroller, "_mp_python", None)
    monkeypatch.setattr(imagecontroller, "_mp_vision", None)
    monkeypatch.setitem(sys.modules, "mediapipe", MagicMock())
    monkeypatch.delitem(sys.modules, "mediapipe.tasks.python", raising=False)
    monkeypatch.delitem(sys.modules, "mediapipe.tasks.python.vision", raising=False)
    original_import = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name == "mediapipe.tasks":
            raise ImportError("broken tasks")
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(builtins, "__import__", broken_import)
        with pytest.raises(ImportError, match="broken tasks"):
            imagecontroller._get_mediapipe()
    assert imagecontroller._mediapipe_module is None

    tasks = ModuleType("mediapipe.tasks")
    python = ModuleType("mediapipe.tasks.python")
    vision = ModuleType("mediapipe.tasks.python.vision")
    tasks.python = python
    python.vision = vision
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python.vision", vision)
    _, loaded_python, loaded_vision = imagecontroller._get_mediapipe()
    assert loaded_python is python
    assert loaded_vision is vision


def test_get_mediapipe_caching():
    mock_mp = MagicMock()
    mock_python = MagicMock()
    mock_vision = MagicMock()
    mock_tasks = MagicMock()
    mock_tasks.python = mock_python
    mock_python.vision = mock_vision

    with patch.dict("sys.modules", {"mediapipe": mock_mp, "mediapipe.tasks": mock_tasks,
                                    "mediapipe.tasks.python": mock_python,
                                    "mediapipe.tasks.python.vision": mock_vision}):
        mp1, py1, vis1 = _get_mediapipe()
        mp2, py2, vis2 = _get_mediapipe()
        assert mp1 is mp2
        assert py1 is py2
        assert vis1 is vis2


def test_load_mp_image_pil_conversion(tmp_path):
    # Create a small dummy WebP image
    img_path = str(tmp_path / "test.webp")
    img = Image.new("RGB", (64, 64), color=(255, 0, 0))
    img.save(img_path, format="WEBP")

    mock_mp = MagicMock()
    mock_image_cls = MagicMock()
    mock_mp.Image = mock_image_cls

    with patch("bagheeraview.core.imagecontroller._get_mediapipe", return_value=(mock_mp, None, None)):
        _load_mp_image(img_path)
        assert mock_image_cls.called
        kwargs = mock_image_cls.call_args.kwargs
        assert "data" in kwargs
        assert isinstance(kwargs["data"], np.ndarray)
        assert kwargs["data"].shape == (64, 64, 3)


def test_detect_faces_mediapipe_webp(qapp, tmp_path):
    img_path = str(tmp_path / "test.webp")
    img = Image.new("RGB", (200, 200), color=(0, 255, 0))
    img.save(img_path, format="WEBP")

    controller = ImageController([], -1)
    try:
        mock_mp = MagicMock()
        mock_python = MagicMock()
        mock_vision = MagicMock()
        mock_detector = MagicMock()

        # Mock detector returning 1 detection
        mock_detection = MagicMock()
        mock_detection.bounding_box.origin_x = 10
        mock_detection.bounding_box.origin_y = 10
        mock_detection.bounding_box.width = 126
        mock_detection.bounding_box.height = 126

        mock_result = MagicMock()
        mock_result.detections = [mock_detection]
        mock_detector.detect.return_value = mock_result
        mock_vision.FaceDetector.create_from_options.return_value = mock_detector

        mock_mp_image = MagicMock()
        mock_mp_image.width = 200
        mock_mp_image.height = 200
        mock_mp.Image.return_value = mock_mp_image

        with patch("bagheeraview.core.imagecontroller._get_mediapipe", return_value=(mock_mp, mock_python, mock_vision)), \
             patch("bagheeraview.core.modeldownload.model_is_valid", return_value=True), \
             patch("bagheeraview.core.imagecontroller._load_mp_image", return_value=mock_mp_image):

            faces = controller._detect_faces_mediapipe(img_path)
            assert len(faces) == 1
            assert faces[0]["type"] == "Face"
            assert faces[0]["w"] == 0.63
            assert faces[0]["h"] == 0.63
    finally:
        controller.cleanup()


def test_invalid_mediapipe_model_is_not_loaded(qapp, monkeypatch):
    vision = MagicMock()
    monkeypatch.setattr(imagecontroller, "_get_mediapipe",
                        lambda: (MagicMock(), MagicMock(), vision))
    monkeypatch.setattr(modeldownload, "model_is_valid",
                        lambda *_: False)
    controller = ImageController([], -1)
    try:
        with pytest.raises(ValueError, match="missing or invalid"):
            controller._detect_faces_mediapipe("/photo.jpg", strict=True)
        vision.FaceDetector.create_from_options.assert_not_called()
    finally:
        controller.cleanup()


@pytest.mark.parametrize("region_type", ["face", "pet"])
@pytest.mark.parametrize("invalid", [False, OSError("model read failed")])
def test_cancellable_detector_reports_invalid_or_unreadable_model(
        qapp, monkeypatch, region_type, invalid):
    monkeypatch.setattr(imagecontroller, "_get_mediapipe",
                        lambda: (object(), object(), object()))

    def validate(*_args):
        if isinstance(invalid, Exception):
            raise invalid
        return invalid

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    controller = ImageController([], -1)
    try:
        detect = (controller._detect_faces_mediapipe if region_type == "face"
                  else controller._detect_pets_mediapipe)
        exception = OSError if isinstance(invalid, Exception) else ValueError
        with pytest.raises(exception, match="model read failed" if exception is OSError
                           else "missing or invalid"):
            detect("/photo.jpg", strict=True, should_stop=lambda: False)
    finally:
        controller.cleanup()


def test_detect_faces_mediapipe_filters_tiny_regions(qapp, tmp_path):
    img_path = str(tmp_path / "test.webp")
    Image.new("RGB", (100, 100), color=(0, 255, 0)).save(img_path, format="WEBP")

    controller = ImageController([], -1)
    try:
        mock_mp = MagicMock()
        mock_python = MagicMock()
        mock_vision = MagicMock()
        mock_detector = MagicMock()
        small_detection = MagicMock()
        small_detection.bounding_box.origin_x = 10
        small_detection.bounding_box.origin_y = 10
        small_detection.bounding_box.width = 39
        small_detection.bounding_box.height = 39
        mock_result = MagicMock()
        mock_result.detections = [small_detection]
        mock_detector.detect.return_value = mock_result
        mock_vision.FaceDetector.create_from_options.return_value = mock_detector
        mock_mp_image = MagicMock()
        mock_mp_image.width = 100
        mock_mp_image.height = 100
        mock_mp.Image.return_value = mock_mp_image

        with patch("bagheeraview.core.imagecontroller._get_mediapipe",
                   return_value=(mock_mp, mock_python, mock_vision)), \
             patch("bagheeraview.core.modeldownload.model_is_valid", return_value=True), \
             patch("bagheeraview.core.imagecontroller._load_mp_image",
                   return_value=mock_mp_image):
            assert controller._detect_faces_mediapipe(img_path) == []
            options = mock_vision.FaceDetectorOptions.call_args.kwargs
            assert options["min_detection_confidence"] == 0.7
    finally:
        controller.cleanup()


def test_minimum_region_size_applies_to_all_automatic_region_types(
        qapp):
    controller = ImageController([], -1)
    try:
        for region_type in ("Face", "Pet", "Body"):
            assert controller._create_region_from_pixels(
                10, 10, 79, 80, 200, 200, region_type) is None
            assert controller._create_region_from_pixels(
                10, 10, 80, 79, 200, 200, region_type) is None
            assert controller._create_region_from_pixels(
                10, 10, 80, 80, 200, 200, region_type) is not None
    finally:
        controller.cleanup()


def test_face_recognition_does_not_upsample_and_filters_tiny_regions(
        qapp, tmp_path):
    img_path = str(tmp_path / "test.jpg")
    Image.new("RGB", (100, 100), color=(0, 255, 0)).save(img_path)
    mock_face_recognition = MagicMock()
    mock_face_recognition.face_locations.return_value = [(10, 49, 49, 10)]
    pixels = np.zeros((100, 100, 3))
    controller = ImageController([], -1)
    try:
        with patch("bagheeraview.core.imagecontroller._get_face_recognition",
                   return_value=mock_face_recognition), \
                patch("bagheeraview.core.imagecontroller.load_oriented_rgb",
                      return_value=pixels):
            assert controller._detect_faces_face_recognition(img_path) == []
        mock_face_recognition.face_locations.assert_called_once_with(
            pixels, number_of_times_to_upsample=0)
    finally:
        controller.cleanup()


def _rotated_jpeg(path, orientation=6):
    """Save a stored 40x80 portrait, top half red and bottom half blue.

    With orientation 6 it is shown as an 80x40 landscape with the blue
    half on the left.
    """
    stored = Image.new("RGB", (40, 80), (255, 0, 0))
    stored.paste((0, 0, 255), (0, 40, 40, 80))
    exif = Image.Exif()
    exif[274] = orientation
    stored.save(path, quality=95, exif=exif.tobytes())
    return str(path)


def test_detectors_see_the_image_as_the_viewer_shows_it(tmp_path):
    path = _rotated_jpeg(tmp_path / "rotated.jpg")
    pixels = imagecontroller.load_oriented_rgb(path)
    assert pixels.shape == (40, 80, 3)
    assert pixels[20, 10, 2] > 200 and pixels[20, 10, 0] < 60  # Blue left.
    assert pixels[20, 70, 0] > 200 and pixels[20, 70, 2] < 60  # Red right.

    mock_mp = MagicMock()
    with patch("bagheeraview.core.imagecontroller._get_mediapipe",
               return_value=(mock_mp, None, None)):
        _load_mp_image(path)
    assert mock_mp.Image.call_args.kwargs["data"].shape == (40, 80, 3)


def test_face_recognition_detects_on_the_oriented_image(qapp, tmp_path):
    path = _rotated_jpeg(tmp_path / "rotated.jpg")
    mock_face_recognition = MagicMock()
    mock_face_recognition.face_locations.return_value = []
    controller = ImageController([], -1)
    try:
        with patch("bagheeraview.core.imagecontroller._get_face_recognition",
                   return_value=mock_face_recognition):
            controller._detect_faces_face_recognition(path)
        image = mock_face_recognition.face_locations.call_args.args[0]
        assert image.shape == (40, 80, 3)
    finally:
        controller.cleanup()


def test_cancel_after_face_inference_does_not_try_another_engine(qapp, monkeypatch):
    cancelled = False
    fallback = MagicMock()

    def infer(*_args, **_kwargs):
        nonlocal cancelled
        cancelled = True
        return []

    monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES",
                        ["face_recognition", "mediapipe"])
    monkeypatch.setitem(imagecontroller.APP_CONFIG, "face_detection_engine",
                        "face_recognition")
    monkeypatch.setattr(imagecontroller, "_get_face_recognition",
                        lambda: MagicMock(face_locations=infer))
    monkeypatch.setattr(imagecontroller, "load_oriented_rgb",
                        lambda _path: np.zeros((100, 100, 3)))
    controller = ImageController(["/photo.jpg"], 0)
    monkeypatch.setattr(controller, "_detect_faces_mediapipe", fallback)
    try:
        with pytest.raises(imagecontroller.DetectionCancelled):
            controller.detect_faces(strict=True, should_stop=lambda: cancelled)
        fallback.assert_not_called()
    finally:
        controller.cleanup()


@pytest.mark.parametrize("engine", ["face_recognition", "mediapipe_face", "mediapipe_pet"])
def test_cancellable_detector_preserves_successful_results(qapp, monkeypatch, engine):
    inference = MagicMock()
    if engine == "face_recognition":
        monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES", [engine])
        monkeypatch.setitem(imagecontroller.APP_CONFIG, "face_detection_engine", engine)
        inference.return_value = [(10, 130, 130, 10)]
        monkeypatch.setattr(imagecontroller, "_get_face_recognition",
                            lambda: SimpleNamespace(face_locations=inference))
        monkeypatch.setattr(imagecontroller, "load_oriented_rgb",
                            lambda _path: np.zeros((200, 200, 3)))
    else:
        is_pet = engine == "mediapipe_pet"
        monkeypatch.setattr(imagecontroller,
                            "AVAILABLE_PET_ENGINES" if is_pet else "AVAILABLE_FACE_ENGINES",
                            ["mediapipe"])
        monkeypatch.setitem(imagecontroller.APP_CONFIG,
                            "pet_detection_engine" if is_pet else "face_detection_engine",
                            "mediapipe")
        monkeypatch.setattr(modeldownload, "model_is_valid", lambda *_args: True)
        python = SimpleNamespace(BaseOptions=lambda **_kwargs: object())
        vision = SimpleNamespace(
            FaceDetectorOptions=lambda **_kwargs: object(),
            ObjectDetectorOptions=lambda **_kwargs: object(),
            FaceDetector=object(), ObjectDetector=object())
        monkeypatch.setattr(imagecontroller, "_get_mediapipe",
                            lambda: (object(), python, vision))
        bbox = SimpleNamespace(origin_x=10, origin_y=10, width=120, height=120)
        inference.return_value = SimpleNamespace(
            detections=[SimpleNamespace(bounding_box=bbox)])
        monkeypatch.setattr(imagecontroller, "_cached_detector",
                            lambda *_args: SimpleNamespace(detect=inference))
        monkeypatch.setattr(imagecontroller, "_load_mp_image",
                            lambda _path: SimpleNamespace(width=200, height=200))

    controller = ImageController(["/photo.jpg"], 0)
    try:
        detect = controller.detect_pets if engine == "mediapipe_pet" else controller.detect_faces
        regions = detect(strict=True, should_stop=lambda: False)
        assert len(regions) == 1
        assert regions[0]["type"] == ("Pet" if engine == "mediapipe_pet" else "Face")
        assert regions[0]["w"] == 0.6
        inference.assert_called_once()
    finally:
        controller.cleanup()


def test_cancellable_face_read_errors_still_trigger_engine_fallback(qapp, monkeypatch):
    monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES",
                        ["face_recognition", "mediapipe"])
    monkeypatch.setitem(imagecontroller.APP_CONFIG, "face_detection_engine",
                        "face_recognition")
    monkeypatch.setattr(imagecontroller, "_get_face_recognition", MagicMock())

    def fail(_path):
        raise OSError("read failed")

    monkeypatch.setattr(imagecontroller, "load_oriented_rgb", fail)
    expected = [{"type": "Face"}]
    fallback = MagicMock(return_value=expected)
    controller = ImageController(["/photo.jpg"], 0)
    monkeypatch.setattr(controller, "_detect_faces_mediapipe", fallback)
    try:
        assert controller.detect_faces(
            strict=True, should_stop=lambda: False) == expected
        fallback.assert_called_once()
    finally:
        controller.cleanup()


def test_face_encodings_crop_the_oriented_image(tmp_path, monkeypatch):
    """The face encoded is the one the viewer shows at the region."""
    path = _rotated_jpeg(tmp_path / "rotated.jpg")
    seen = []

    def encode(img, region):
        seen.append((img.size, img.convert("RGB").getpixel((10, 20))))
        return [0.0]

    monkeypatch.setattr(personrecognition, "_encode_face_region", encode)
    left = {"x": 0.25, "y": 0.5, "w": 0.25, "h": 0.5}
    assert personrecognition.extract_face_encoding(path, left) == [0.0]
    assert personrecognition.extract_face_encodings(path, [left]) == [[0.0]]
    assert personrecognition.extract_face_encodings(
        path, [left], should_stop=lambda: False) == [[0.0]]
    for size, (red, _green, blue) in seen:
        assert size == (80, 40)
        assert blue > 200 and red < 60


def test_face_encoding_cancellation_stops_before_next_face(tmp_path, monkeypatch):
    path = _rotated_jpeg(tmp_path / "rotated.jpg")
    cancelled = False
    encoded = []

    def encode(_image, region):
        nonlocal cancelled
        encoded.append(region)
        cancelled = True
        return [0.0]

    monkeypatch.setattr(personrecognition, "_encode_face_region", encode)
    region = {"x": 0.25, "y": 0.5, "w": 0.25, "h": 0.5}
    assert personrecognition.extract_face_encodings(
        path, [region, region], should_stop=lambda: cancelled) is None
    assert encoded == [region]


def test_face_encoding_read_failure_is_logged_with_cancellable_read(
        monkeypatch, caplog):
    def fail(_path):
        raise OSError("read failed")

    monkeypatch.setattr(personrecognition, "_read_encoding_image", fail)
    assert personrecognition.extract_face_encodings(
        "/image.jpg", [{}], should_stop=lambda: False) == [None]
    assert "read failed" in caplog.text
