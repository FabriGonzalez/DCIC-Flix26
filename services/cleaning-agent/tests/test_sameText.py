"""Rating copiado de reseñas con el mismo texto (B16)."""

from app.sameText import copyRatingFromSameText

TEXT = "Really solid piece of entertainment with a lot of heart."


def _review(_id, rating=None, comment=TEXT, deleted=False, commentHidden=False):
    return {"_id": _id, "rating": rating, "comment": comment, "deleted": deleted, "commentHidden": commentHidden}


def _copy(reviews):
    result, changes = copyRatingFromSameText(reviews)
    return {r["_id"]: r for r in result}, changes


def test_copiesUnanimousRatingWithNote():
    byId, changes = _copy([_review(1), _review(2, 4), _review(3, 4)])
    assert byId[1]["rating"] == 4
    assert [(c.field, c.rule, c.before, c.after, c.note) for c in changes[1]] == [
        ("rating", "B16", None, 4, "copiado de 2 reseñas con el mismo texto")
    ]
    assert set(changes) == {1}


def test_singleSourceIsEnough():
    byId, changes = _copy([_review(1), _review(2, 3)])
    assert byId[1]["rating"] == 3
    assert changes[1][0].note == "copiado de 1 reseña con el mismo texto"


def test_disagreeingSourcesLeaveItForTheLlm():
    byId, changes = _copy([_review(1), _review(2, 2), _review(3, 5)])
    assert byId[1]["rating"] is None and changes == {}


def test_onlyExactSameText():
    byId, changes = _copy([_review(1), _review(2, 4, comment=TEXT + " ")])
    assert byId[1]["rating"] is None and changes == {}


def test_deletedOrHiddenReviewsAreNotSources():
    byId, changes = _copy([_review(1), _review(2, 4, deleted=True), _review(3, 5, commentHidden=True)])
    assert byId[1]["rating"] is None and changes == {}


def test_onlyReviewsThatNeedInferenceAreFilled():
    # Borrada u oculta: el LLM tampoco la tocaría.
    byId, changes = _copy([_review(1, deleted=True), _review(2, commentHidden=True), _review(3, 4)])
    assert byId[1]["rating"] is None and byId[2]["rating"] is None and changes == {}


def test_copiedRatingIsNotASource():
    # Dos sin rating con el mismo texto y ninguna fuente: ninguna se llena.
    byId, changes = _copy([_review(1), _review(2)])
    assert changes == {}


def test_inputIsNotModified():
    reviews = [_review(1), _review(2, 4)]
    copyRatingFromSameText(reviews)
    assert reviews[0]["rating"] is None
