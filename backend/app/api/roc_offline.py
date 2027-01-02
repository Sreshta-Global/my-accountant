"""ROC > Annual filing > Filing: fills the Excel files that MCA gives for one company and one year. The app never signs in to MCA. Nothing of the files is kept."""

import base64
import io
import zipfile

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api import roc as base
from app.api.roc_year import _open, filed
from app.core.deps import Ctx, current_ctx
from app.roc import offline as of

router = APIRouter(prefix="/api/roc", tags=["roc"])


@router.post("/clients/{cid}/years/{fy}/offline")
def fill_offline(cid: int, fy: str, files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """MCA's zip, or the Excel files in it. Gives the same files back with what the app knows, and lists the rest."""
    c, f, _, _ = _open(ctx, cid, fy, "prepare")
    if len(files) > of.MAX_FILES:
        raise HTTPException(400, f"Upload up to {of.MAX_FILES} files at a time")
    sheets: list[of.Sheet] = []
    try:
        for x in files:
            for name, data in of.unpack(x.filename or "file", x.file.read(of.MAX_FILE + 1)):
                if len(sheets) >= of.MAX_FILES:
                    raise of.Unreadable("There are too many Excel files in the zip. Upload the zip as it came from MCA.")
                s = of.read(name, data)
                of.check(f, s)
                if old := next((y for y in sheets if y.form == s.form), None):
                    raise of.Unreadable(f"{old.name} and {s.name} are both {s.title}. Upload only the latest one from MCA.")
                sheets.append(s)
        if not sheets:
            raise of.Unreadable("There is no Excel file from MCA in this upload.")
        of.fill(f, sheets)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for s in sheets:
                z.writestr(s.name, of.write(s))
    except of.Unreadable as e:
        raise HTTPException(409, str(e)) from e
    base._log(ctx, "offline", c, "client", c.id, fy=fy, forms={s.form: len(s.put) for s in sheets})
    return {
        "name": f"{' and '.join(s.title for s in sheets if s.form in ('aoc4', 'mgt7a')) or 'MCA files'} {fy} {c.name} filled.zip", "zip": base64.b64encode(out.getvalue()).decode(), "filed": filed(ctx, c.id, fy),
        "forms": [{"form": s.form, "title": s.title, "file": s.name, "filled": len(s.put), "left": s.left, "differs": s.differs, "look": s.look} for s in sheets],
    }
