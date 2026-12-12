"""Reusable photo settings and transactional packaging for conversion recipes."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .archive_tools import ArchiveCreationCancelled, ArchiveCreationError, ExtractionError, _member_path, create_archive
from .converter import (
    MAX_RESIZE_SIDE, OUTPUT_FORMATS, ConversionError, ConversionOptions, ResizeOptions,
    _publish, _publish_directory, convert_image,
)
from .i18n import N_, tr
from .rename_tools import RenameOptions


RECIPE_FORMATS = {"WEBP": "WebP", "JPG": "JPG", "PNG": "PNG"}
RECIPE_SETTINGS = "recipes/images"
EXPLORER_RECIPE = "recipes/explorer_image"


class RecipeError(ValueError):
    pass


class RecipeCancelled(RecipeError):
    pass


@dataclass(frozen=True)
class ImageRecipe:
    name: str
    format: str = "WEBP"
    quality: int = 88
    max_edge: int = 1600
    remove_exif: bool = True
    remove_xmp: bool = True
    remove_icc: bool = False
    numbered: bool = False
    zip_output: bool = True

    def __post_init__(self):
        name_error = N_("Dosya adında kullanılabilecek en fazla 48 karakterlik bir tarif adı girin.")
        try:
            if not isinstance(self.name, str) or not 0 < len(self.name) <= 48 or self.name != self.name.strip():
                raise RecipeError(tr(name_error))
            if _member_path(self.name) != (self.name,):
                raise RecipeError(tr(name_error))
        except ExtractionError as error:
            raise RecipeError(tr(name_error)) from error
        if not isinstance(self.format, str) or self.format not in RECIPE_FORMATS:
            raise RecipeError(tr("Tarif için WebP, JPG veya PNG çıktı biçimini seçin."))
        if type(self.quality) is not int or not 1 <= self.quality <= 100:
            raise RecipeError(tr("Kalite 1 ile 100 arasında olmalı."))
        if type(self.max_edge) is not int or not 0 <= self.max_edge <= MAX_RESIZE_SIDE:
            raise RecipeError(tr("Uzun kenar sınırı 0 ile {maximum} piksel arasında olmalı.", maximum=MAX_RESIZE_SIDE))
        if any(type(value) is not bool for value in (
            self.remove_exif, self.remove_xmp, self.remove_icc, self.numbered, self.zip_output,
        )):
            raise RecipeError(tr("Tarif ayarları geçersiz."))


SHARE_RECIPE = ImageRecipe(N_("Paylaşıma hazırla"))


@dataclass(frozen=True)
class RecipeResult:
    output: Path
    count: int
    first_frames: int


def _recipe_key(name: str) -> str:
    return sha256(name.casefold().encode("utf-8")).hexdigest()


def read_recipes(settings) -> list[ImageRecipe]:
    settings.sync()
    records = []
    settings.beginGroup(RECIPE_SETTINGS)
    try:
        for key in settings.childKeys():
            try:
                record = ImageRecipe(**json.loads(settings.value(key, "", type=str)))
            except (TypeError, ValueError, RecursionError):
                continue
            if key == _recipe_key(record.name) and record.name.casefold() != SHARE_RECIPE.name.casefold():
                records.append(record)
    finally:
        settings.endGroup()
    return sorted(records, key=lambda recipe: recipe.name.casefold())


def save_recipe(settings, recipe: ImageRecipe) -> None:
    if recipe.name.casefold() == SHARE_RECIPE.name.casefold():
        raise RecipeError(tr("Hazır tarifi kopyalamak için farklı bir tarif adı girin."))
    settings.setValue(f"{RECIPE_SETTINGS}/{_recipe_key(recipe.name)}", json.dumps(asdict(recipe), ensure_ascii=False))
    settings.sync()
    if settings.status() != settings.Status.NoError:
        raise RecipeError(tr("Tarif kaydedilemedi."))


def remember_explorer_recipe(settings, recipe: ImageRecipe) -> None:
    if recipe != SHARE_RECIPE and recipe not in read_recipes(settings):
        raise RecipeError(tr("Sağ tık menüsünde kullanmak için önce tarifi kaydedin."))
    settings.setValue(EXPLORER_RECIPE, _recipe_key(recipe.name))
    settings.sync()
    if settings.status() != settings.Status.NoError:
        raise RecipeError(tr("Sağ tık tarifi kaydedilemedi."))


def explorer_recipe(settings) -> ImageRecipe:
    records = read_recipes(settings)
    selected = settings.value(EXPLORER_RECIPE, "", type=str)
    return next((recipe for recipe in records if _recipe_key(recipe.name) == selected), SHARE_RECIPE)


def run_recipe(recipe, files, destination=None, *, cancelled=lambda: False, progress=lambda count: None) -> RecipeResult:
    sources = list(dict.fromkeys(path.expanduser().resolve() for path in files))
    if not sources:
        raise RecipeError(tr("Tarife eklenecek en az bir görsel seçin."))
    if cancelled():
        raise RecipeCancelled(tr("Tarif durduruldu."))
    root = destination if destination is not None else sources[0].parent / "Formatlas"
    root.mkdir(parents=True, exist_ok=True)
    resize = ResizeOptions("pixels", recipe.max_edge, recipe.max_edge) if recipe.max_edge else ResizeOptions()
    extension = OUTPUT_FORMATS[recipe.format][1]
    naming = RenameOptions(start=1 if recipe.numbered else None, extension=extension)
    first_frames = 0
    with TemporaryDirectory(dir=root, prefix=".formatlas-recipe-") as temporary:
        workspace = Path(temporary)
        payload = workspace / "outputs"
        payload.mkdir()
        options = ConversionOptions(
            recipe.format, workspace / "encoding", recipe.quality, not recipe.remove_exif, resize,
        )
        outputs = []
        names: set[str] = set()
        for index, path in enumerate(sources):
            if cancelled():
                raise RecipeCancelled(tr("Tarif durduruldu."))
            try:
                result = convert_image(path, options, keep_xmp=not recipe.remove_xmp, keep_icc=not recipe.remove_icc)
            except ConversionError as error:
                raise RecipeError(f"{path.name} · {error}") from error
            stem = Path(naming.name_for(path, index)).stem
            chosen = stem
            suffix = 1
            while (chosen + extension).casefold() in names:
                chosen = f"{stem} ({suffix})"
                suffix += 1
            output = _publish(result.destination, payload, chosen, extension)
            outputs.append(output)
            names.add(output.name.casefold())
            first_frames += int(result.multiple_frames and not result.animation_preserved)
            progress(index + 1)
        if cancelled():
            raise RecipeCancelled(tr("Tarif durduruldu."))
        output_name = tr(recipe.name) if recipe.name.casefold() == SHARE_RECIPE.name.casefold() else recipe.name
        if recipe.zip_output:
            try:
                output = create_archive(outputs, root, "zip", f"{output_name}.zip", cancelled=cancelled)
            except ArchiveCreationCancelled as error:
                raise RecipeCancelled(tr("Tarif durduruldu.")) from error
            except ArchiveCreationError as error:
                raise RecipeError(str(error)) from error
        else:
            output = _publish_directory(payload, root, output_name)
    return RecipeResult(output, len(sources), first_frames)
