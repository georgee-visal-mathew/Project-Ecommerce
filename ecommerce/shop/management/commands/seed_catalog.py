"""Fill an empty shop with the starting catalogue.

    python manage.py seed_catalog

Loads categories and products from shop/fixtures/catalog.json (only if the shop
has no categories yet, so it is safe to run on every deploy), then copies their
images from the repo's media folder into wherever uploads are stored (the
server's disk or cloud storage), skipping any that are already there.
"""
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management import BaseCommand, call_command

from shop.models import Categories, Product


class Command(BaseCommand):
    help = "Load the starting catalogue and its images into an empty shop."

    def handle(self, *args, **options):
        if Categories.objects.exists():
            self.stdout.write("Catalogue already present; not loading products.")
        else:
            call_command('loaddata', 'catalog', verbosity=0)
            self.stdout.write(self.style.SUCCESS(
                f"Loaded {Categories.objects.count()} categories and {Product.objects.count()} products."))

        seed_dir = Path(settings.SEED_MEDIA_DIR)
        copied = 0
        for obj in list(Categories.objects.all()) + list(Product.objects.all()):
            name = obj.image.name if obj.image else ''
            src = seed_dir / name
            if not name or not src.is_file() or default_storage.exists(name):
                continue
            with src.open('rb') as fh:
                saved = default_storage.save(name, File(fh))
            if saved != name:  # storage renamed it; point the record at the stored file
                type(obj).objects.filter(pk=obj.pk).update(image=saved)
            copied += 1
        self.stdout.write(f"Copied {copied} image(s) to media storage.")
