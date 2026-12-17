import io
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np
import streamlit as st
from PIL import Image
from streamlit.testing.v1 import AppTest

from src.database import db
from src.pipelines import face_pipeline
from src.screens import teacher_screen


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


class AttendanceTest(unittest.TestCase):
    def test_student_scan_reports_database_outage(self):
        photo = io.BytesIO()
        Image.new("RGB", (32, 32)).save(photo, format="PNG")
        photo.seek(0)
        face_pipeline.get_trained_model.clear()
        self.addCleanup(face_pipeline.get_trained_model.clear)

        with (
            patch.object(st, "camera_input", return_value=photo),
            patch.object(face_pipeline, "get_face_embeddings", return_value=[np.zeros(128)]),
            patch.object(db, "supabase") as client,
        ):
            execute = client.table.return_value.select.return_value.execute
            execute.side_effect = httpx.ConnectError("[Errno -2] Name or service not known")
            app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
            next(button for button in app.button if button.label == "Student portal").click().run()

            self.assertEqual([error.message for error in app.exception], [])
            self.assertTrue(any("database is temporarily unavailable" in error.value for error in app.error))
            client.table.assert_called_once_with("students")

            execute.side_effect = None
            execute.return_value.data = []
            photo.seek(0)
            app.button(key="retry_database").click().run()
            self.assertEqual([error.message for error in app.exception], [])
            self.assertFalse(app.error)
            self.assertEqual(execute.call_count, 2)

    def test_face_analysis_with_no_enrolled_students(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=30)
        app.session_state["login_type"] = "teacher"
        app.session_state["teacher_data"] = {"teacher_id": 1, "name": "Test Teacher"}
        app.session_state["current_teacher_tab"] = "take_attendance"
        app.session_state["attendance_images"] = [Image.new("RGB", (32, 32))]

        with (
            patch.object(teacher_screen, "get_teacher_subjects", return_value=[
                {"subject_id": 1, "name": "Test Subject", "subject_code": "TEST"}
            ]),
            patch.object(teacher_screen, "predict_attendance", return_value=({}, [], 0)),
            patch.object(teacher_screen, "supabase") as client,
        ):
            client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
            app.run()
            next(button for button in app.button if button.label == "Run Face Analysis").click().run()

        self.assertEqual([error.message for error in app.exception], [])
        self.assertTrue(any("No students enrolled" in warning.value for warning in app.warning))
        self.assertFalse(any(button.label == "Confirm & Save" for button in app.button))

    def test_face_models_load_from_installed_dependencies(self):
        self.assertTrue(all(model is not None for model in face_pipeline.load_dlib_models()))
        self.assertEqual(face_pipeline.get_face_embeddings(np.zeros((32, 32, 3), dtype=np.uint8)), [])
