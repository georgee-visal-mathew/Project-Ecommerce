#!/usr/bin/env bash
# Runs once per deploy, before the site starts: install packages and gather static files.
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --no-input
