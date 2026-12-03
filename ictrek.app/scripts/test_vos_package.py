import json
import pathlib
import tempfile
import unittest

import yaml

import package
from vos_version import next_version


class PackageTest(unittest.TestCase):
    def test_profiles_routes_and_archives(self):
        package.DIST.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=package.DIST.parent) as workspace:
            dir_ = pathlib.Path(workspace)
            stage = dir_ / "stage"
            images = {key: f"{package.REPOSITORY}:{sheet[0]}_test" for key, sheet in package.PROFILES.items()}
            version = "0.45.0-vos.01"
            package.render(version, images, stage, ">=0.0.108")
            manifest = yaml.safe_load((stage / "manifest.yml").read_text())
            self.assertEqual(manifest["dependencies"]["apps"][0]["version"], ">=0.0.108")
            saved, package.DIST = package.DIST, dir_
            try:
                self.assertTrue(package.package(version, stage).is_file())
            finally:
                package.DIST = saved

    def test_backend_image_catalog_is_declared(self):
        # V-Scheduler parses this line out of the installed compose and rejects the
        # whole catalog when any entry fails published_images().
        with tempfile.TemporaryDirectory(dir=package.DIST.parent) as workspace:
            stage = pathlib.Path(workspace) / "stage"
            images = {key: f"{package.REPOSITORY}:{sheet[0]}_test" for key, sheet in package.PROFILES.items()}
            package.render("0.45.0-vos.01", images, stage, ">=0.0.108")
            declaration = "x-v-scheduler-backend-images:"
            declarations = [line[len(declaration):] for line in (stage / "docker-compose.yml").read_text().splitlines()
                            if line.startswith(declaration)]
            self.assertEqual(len(declarations), 1)
            catalog = json.loads(declarations[0].strip())
            self.assertEqual(sorted(catalog), sorted(package.WORKER_IMAGES))
            self.assertLessEqual(len(catalog), 64)
            for profile, image in catalog.items():
                self.assertRegex(profile, r"^[A-Za-z0-9_.-]{1,80}$")
                self.assertRegex(image, r"^[^/]+/.+:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
                self.assertEqual(image, images[package.WORKER_IMAGES[profile]])

    def test_upstream_revision_reset(self):
        self.assertEqual(next_version("0.45.0", "0.45.0"), "0.45.0-vos.01")
        self.assertEqual(next_version("0.45.0-vos.01", "0.45.0"), "0.45.0-vos.02")
        self.assertEqual(next_version("0.45.0-vos.99", "0.46.0"), "0.46.0-vos.01")
