"""The Calculation question on the forms side: saving one (the tree is the server's own), the
builder's checks, and working values out while answers are validated."""
import pytest

from apps.forms.formula import Outcome, parse
from apps.forms.models import Field, FormVersion
from apps.forms.rules import (
    Container,
    FieldSpec,
    FormSpec,
    calc_values,
    choice_labels,
    evaluate_form,
    validate_answers,
)

from .test_rule_validation import V, validate

pytestmark = pytest.mark.django_db
OPTIONS = [{"key": "ok", "label": "Ok"}, {"key": "not_ok", "label": "Not OK"}]
CHASSIS = {"chassis_no": "MA3YPKCSKTJ273129"}


@pytest.fixture
def form_v(make_form, tree):
    form = make_form()
    v = form["draft_version"]["id"]
    return v, tree(v)["pages"][0]["sections"][0]["id"]


def calc(add_field, s, key, formula, **config):
    return add_field(s, key, type="calc", config={"formula": formula, **config})


# ---------------------------------------------------------------- saving

def test_the_tree_is_read_from_the_formula_and_a_sent_one_is_replaced(form_v, add_field, admin):
    _, s = form_v
    add_field(s, "km", type="number")
    r = calc(add_field, s, "fee", "400 + {inspection.km} * 2", ast={"num": 1}, decimals=2,
             money=True)
    assert r.status_code == 201, r.json()                      # a sent tree is never kept
    assert Field.objects.get(key="fee").config["ast"] == parse("400 + {inspection.km} * 2")
    # the web sends the stored config back with the formula changed (and the old tree in it)
    sent = {**r.json()["config"], "formula": "1 + 1"}
    r = admin.patch(f"/api/v1/fields/{r.json()['id']}", {"config": sent}, format="json")
    assert r.status_code == 200 and Field.objects.get(key="fee").config["ast"] == parse("1 + 1")


def test_a_copied_config_must_carry_its_own_tree():
    from apps.forms.fieldtypes import ConfigError, validate_config

    validate_config("calc", {"formula": "1", "ast": parse("1")})
    with pytest.raises(ConfigError):
        validate_config("calc", {"formula": "1", "ast": {"num": 2}})


@pytest.mark.parametrize("config", [
    {}, {"formula": 5}, {"formula": "1 +"}, {"formula": "1", "decimals": 5},
    {"formula": "1", "money": "yes"}, {"formula": "1", "overwrite": 1},
])
def test_bad_config_is_refused(form_v, add_field, config):
    _, s = form_v
    r = add_field(s, "fee", type="calc", config=config)
    assert r.status_code == 400 and r.json()["code"] == "INVALID_CONFIG"


# ---------------------------------------------------------------- the builder's checks

def test_a_clean_calculation_has_no_issues(form_v, add_field, admin, make_form, tree):
    booking = make_form(key="booking", kind="booking")
    bs = tree(booking["draft_version"]["id"])["pages"][0]["sections"][0]["id"]
    add_field(bs, "grade", type="single_choice", config={"options": OPTIONS})
    v, s = form_v
    add_field(s, "km", type="number")
    calc(add_field, s, "fee", 'IF({booking.grade} = "ok", 1, 0) + {inspection.km}')
    calc(add_field, s, "double", "{inspection.fee} * 2")
    assert validate(admin, v) == set()


def test_unknown_and_unusable_questions(form_v, add_field, admin):
    v, s = form_v
    add_field(s, "pic", type="photo")
    calc(add_field, s, "fee", "{inspection.nope} + {inspection.pic} + {start.x} + {booking.x}")
    FormVersion.objects.filter(pk=v).update(use_start=False)
    issues = validate(admin, v)
    path = "fields.fee.config.formula"
    assert {(path, "UNKNOWN_FIELD"), (path, "NOT_IN_FORMULA"), (path, "FORM_NOT_INCLUDED")} \
        <= issues


def test_only_a_lookup_answer_can_be_named_with_a_dot(form_v, add_field, admin):
    v, s = form_v
    add_field(s, "km", type="number")
    calc(add_field, s, "fee", "{inspection.km.copied.booking.km} + 1")
    assert ("fields.fee.config.formula", "UNKNOWN_FIELD") in validate(admin, v)


def test_calculations_in_a_loop(form_v, add_field, admin):
    v, s = form_v
    for key, formula in (("fa", "{inspection.fb} + 1"), ("fb", "{inspection.fa} + 1"),
                         ("fc", "{inspection.fc}"),
                         ("fd", "{inspection.fa}")):          # uses the loop, isn't in it
        assert calc(add_field, s, key, formula).status_code == 201
    issues = validate(admin, v)
    assert ("fields.fa.config.formula", "CYCLE") in issues
    assert ("fields.fc.config.formula", "CYCLE") in issues


def test_rules_may_not_read_a_calculation(form_v, add_field, admin):
    v, s = form_v
    calc(add_field, s, "fee", "1")
    add_field(s, "fb", show_if={">": [V("inspection.fee"), 0]})
    assert ("fields.fb.show_if", "CALC_IN_RULE") in validate(admin, v)


def test_no_overwrite_on_the_booking_form(make_form, add_field, admin, tree):
    booking = make_form(key="booking", kind="booking")
    v = booking["draft_version"]["id"]
    s = tree(v)["pages"][0]["sections"][0]["id"]
    calc(add_field, s, "fee", "1", overwrite=True)
    assert ("fields.fee.config.overwrite", "NO_OVERWRITE_HERE") in validate(admin, v)


def test_an_unreadable_formula_is_reported_once(form_v, add_field, admin):
    v, s = form_v
    f = calc(add_field, s, "fee", "1").json()
    Field.objects.filter(pk=f["id"]).update(config={"formula": "1 +"})     # broken behind our back
    issues = validate(admin, v)
    assert ("fields.fee.config", "INVALID_CONFIG") in issues
    assert not any(p == "fields.fee.config.formula" for p, _ in issues)


# ---------------------------------------------------------------- working out

def spec(*fields):
    return FormSpec(form="inspection", containers=[Container("p", "page"),
                                                   Container("s", "section", "p")],
                    fields=[FieldSpec(section="s", **f) for f in fields])


def km():
    return {"key": "km", "type": "number"}


def fee(formula, **kw):
    return {"key": kw.pop("key", "fee"), "type": "calc", "tree": parse(formula), **kw}


def test_calculations_use_each_other_in_order():
    s = spec(fee("{inspection.fee} * 2", key="double"), km(), fee("{inspection.km} + 1"))
    r = evaluate_form(s, {"inspection": {"km": 4}}, "2026-12-02")
    assert r.calc == {"double": Outcome(value=10), "fee": Outcome(value=5)}


def test_hidden_counts_as_empty_and_an_overwrite_wins():
    s = spec({**km(), "visible": False}, fee("{inspection.km} + 1"),
             fee("2", key="hid", visible=False), fee("{inspection.hid} + 1", key="uses_hid"))
    r = evaluate_form(s, {"inspection": {"km": 4}}, "2026-12-02",
                      calc_overrides={"uses_hid": 99})
    assert r.calc == {"fee": Outcome(waiting=("inspection.km",)), "hid": None,
                      "uses_hid": Outcome(value=99)}


def test_options_match_by_label_here_and_by_given_labels_elsewhere():
    s = spec({"key": "grade", "type": "single_choice", "options": OPTIONS},
             fee('IF({inspection.grade} = "not ok", 1, 0) + IF({end.mode} = "Cash", 10, 0)'
                 ' + IF({end.tags} = "a", 0, 0)'))
    answers: dict[str, dict] = {"inspection": {"grade": "not_ok"},
                                "end": {"mode": "cash", "tags": ["a"]}}
    r = evaluate_form(s, answers, "2026-12-02", labels={"end.mode": {"cash": "Cash"}})
    assert r.calc["fee"] == Outcome(waiting=("end.tags",))     # a list is never a value
    answers["end"]["tags"] = "a"
    r = evaluate_form(s, answers, "2026-12-02", labels={"end.mode": {"cash": "Cash"}})
    assert r.calc["fee"] == Outcome(value=11)


def test_a_copy_without_its_tree_is_read_from_its_formula(form_v, add_field):
    from apps.forms.rules import spec_from_version

    v, s = form_v
    add_field(s, "km", type="number")
    f = calc(add_field, s, "fee", "{inspection.km} + 1").json()
    calc(add_field, s, "broken", "1")
    Field.objects.filter(pk=f["id"]).update(config={"formula": "{inspection.km} + 1"})
    Field.objects.filter(key="broken").update(config={"formula": "1 +"})
    version = FormVersion.objects.get(pk=v)
    cleaned, _ = validate_answers(version, {"inspection": {"km": 2, **CHASSIS}}, "2026-12-02")
    assert cleaned["fee"] == 3 and "broken" not in cleaned
    assert {f.key: f.tree is None for f in spec_from_version(version).fields
            if f.type == "calc"} == {"fee": False, "broken": True}


def test_publishing_a_form_that_breaks_a_live_formula_is_reported(make_form, add_field, admin,
                                                                   tree):
    from apps.forms.rules import dependent_issues

    booking = make_form(key="booking", kind="booking")
    bv = booking["draft_version"]["id"]
    bs = tree(bv)["pages"][0]["sections"][0]["id"]
    add_field(bs, "km", type="photo")                    # a formula can't use a photo
    form = make_form()
    v = form["draft_version"]["id"]
    calc(add_field, tree(v)["pages"][0]["sections"][0]["id"], "fee", "{booking.km} * 2")
    FormVersion.objects.filter(pk=v).update(status="published")
    issues = dependent_issues(FormVersion.objects.get(pk=bv))
    assert [i.code for i in issues] == ["NOT_IN_FORMULA"]


def test_a_loop_that_got_past_the_builder_is_an_error_not_a_hang():
    s = spec(fee("{inspection.b}", key="a"), fee("{inspection.a}", key="b"))
    r = evaluate_form(s, {}, "2026-12-02")
    assert r.calc == {"a": Outcome(error="CYCLE"), "b": Outcome(error="CYCLE")}


def test_validated_answers_hold_the_servers_value(form_v, add_field):
    v, s = form_v
    add_field(s, "km", type="number")
    calc(add_field, s, "fee", "400 + {inspection.km} * 2", overwrite=True)
    calc(add_field, s, "fixed", "{inspection.km}")
    version = FormVersion.objects.get(pk=v)
    cleaned, errors = validate_answers(version, {"inspection": {"km": 10, "fee": 1, **CHASSIS}},
                                       "2026-12-02")
    assert errors == {} and cleaned == {"km": 10, "fee": 420, "fixed": 10, **CHASSIS}
    cleaned, _ = validate_answers(version, {"inspection": {**CHASSIS}}, "2026-12-02")
    assert cleaned == CHASSIS                                    # waiting: left empty
    cleaned, _ = validate_answers(version, {"inspection": {"km": 10, **CHASSIS}}, "2026-12-02",
                                  calc_overrides={"fee": 500, "fixed": 7})
    assert cleaned == {"km": 10, "fee": 500, "fixed": 10, **CHASSIS}   # only where allowed
    assert calc_values(version, {"inspection": {"km": 1}}, "2026-12-02") == \
        {"fee": 402, "fixed": 1}


def test_calc_values_of_a_form_without_calculations(form_v):
    v, _ = form_v
    assert calc_values(FormVersion.objects.get(pk=v), {}, "2026-12-02") == {}


def test_choice_labels_come_from_other_forms(make_form, add_field, tree):
    booking = make_form(key="booking", kind="booking")
    bs = tree(booking["draft_version"]["id"])["pages"][0]["sections"][0]["id"]
    add_field(bs, "grade", type="single_choice", config={"options": OPTIONS})
    add_field(bs, "note")
    f = Field(key="fee", type="calc", config={
        "ast": parse("{booking.grade} + {booking.note} + {inspection.km}")})
    assert choice_labels([f], "inspection") == {"booking.grade": {"ok": "Ok", "not_ok": "Not OK"}}


# ---------------------------------------------------------------- users, the Review, Show answer

def test_a_user_question_matches_the_persons_username(make_form, add_field, tree, make_user):
    booking = make_form(key="booking", kind="booking")
    bs = tree(booking["draft_version"]["id"])["pages"][0]["sections"][0]["id"]
    add_field(bs, "inspector", type="user_picker", config={"role": "expert"})
    add_field(bs, "owner", type="user_picker", config={"role": "ops"})
    priya = make_user(username="priyanshu")
    f = Field(key="fee", type="calc", config={
        "ast": parse('IF({booking.inspector} = "Priyanshu", 450, 400) + 0 * {booking.owner}')})
    labels = choice_labels([f], "inspection")
    assert labels["booking.inspector"][str(priya.pk)] == "priyanshu"
    assert labels["booking.owner"] is labels["booking.inspector"]        # one user list
    s = spec(fee('IF({booking.inspector} = "Priyanshu", 450, 400)'))
    r = evaluate_form(s, {"booking": {"inspector": priya.pk}}, "2026-12-02", labels=labels)
    assert r.calc["fee"] == Outcome(value=450)


def test_a_review_formula_and_show_answer_can_name_every_part(make_form, add_field, admin, tree):
    from apps.forms.models import Form

    pdi = make_form()
    add_field(tree(pdi["draft_version"]["id"])["pages"][0]["sections"][0]["id"], "km",
              type="number")
    v = Form.objects.get(type="review").versions.get(status="draft").id
    s = tree(v)["pages"][0]["sections"][0]["id"]
    calc(add_field, s, "pay", "{inspection.km} + {review.conveyance}")
    add_field(s, "selfie_shown", type="show_answer", config={"source": "start.selfie"})
    add_field(s, "ghost", type="show_answer", config={"source": "start.nope"})
    add_field(s, "itself", type="show_answer", config={"source": "review.itself"})
    add_field(s, "one_type_only", type="show_answer", config={"source": "inspection.ev_only"})
    issues = validate(admin, v)
    assert not any(p.startswith("fields.one_type_only") for p, _ in issues)
    assert ("fields.ghost.config.source", "UNKNOWN_FIELD") in issues
    assert ("fields.itself.config.source", "UNKNOWN_FIELD") in issues
    assert not any(p.startswith(("fields.pay", "fields.selfie_shown")) for p, _ in issues)


def test_a_default_is_an_answer_of_the_questions_kind(form_v, add_field, admin):
    v, s = form_v
    for bad in ("1 +", "many", True, None, ""):              # not a number, or empty
        r = add_field(s, "km", type="number", config={"default": bad})
        assert r.status_code == 400 and r.json()["code"] == "INVALID_CONFIG", bad
    r = add_field(s, "fee", type="currency", config={"min": 100, "max": 500, "default": 50})
    assert r.status_code == 400 and "valid answer" in r.json()["detail"]   # below the smallest
    assert add_field(s, "km", type="number", config={"default": 5}).status_code == 201
    assert add_field(s, "ok", type="yes_no", config={"default": True}).status_code == 201
    r = add_field(s, "ok2", type="yes_no", config={"default": "TRUE"})
    assert r.status_code == 400
    r = add_field(s, "pick", type="single_choice",
                  config={"options": [{"key": "a", "label": "A"}], "default": "b"})
    assert r.status_code == 400                                          # not one of its options
    assert not any(p.startswith(("fields.km", "fields.ok")) for p, _ in validate(admin, v))
    add_field(s, "seen", type="show_answer", config={"source": "booking.city"})
    add_field(s, "pay", type="show_answer", config={"source": "review.total_fee"})
    issues = validate(admin, v)
    assert ("fields.pay.config.source", "UNKNOWN_FIELD") in issues   # the Review: never to experts
    assert not any(p == "fields.seen.config.source" for p, _ in issues)  # any other form: fine


def test_a_default_is_kept_as_its_answer_is(form_v, add_field):
    v, s = form_v
    f = add_field(s, "when", type="datetime", config={"default": "2026-12-03T10:30:00+05:30"}).json()
    assert f["config"] == {"default": "2026-12-03T10:30:00+05:30"}
    f = add_field(s, "mob", type="phone", config={"default": "+91 98765 43210"}).json()
    assert f["config"]["default"] == "+919876543210"                     # as an answer is kept


def tree_section(admin, version_id):
    return admin.get(f"/api/v1/form-versions/{version_id}").json()["pages"][0]["sections"][0]["id"]


@pytest.mark.parametrize("type,config,default", [
    ("multi_choice", {"options": [{"key": "a", "label": "A"}, {"key": "b", "label": "B"}]}, ["a", "b"]),
    ("date", {}, "2026-12-03"), ("time", {}, "10:30"), ("datetime", {}, "2026-12-03T10:30:00+05:30"),
    ("phone", {}, "9876543210"), ("master_list", {"list": "cities"}, "pune"),
    ("user_picker", {"role": "expert"}, "expert"),
    ("currency", {}, 300), ("yes_no", {}, False), ("long_text", {}, "All fine")])
def test_every_question_with_an_answer_may_have_a_default(form_v, add_field, type, config,
                                                          default, api_as):
    from apps.accounts.models import Role
    from apps.forms.models import MasterList

    lst, _ = MasterList.objects.get_or_create(key="cities", defaults={"name": "Cities"})
    lst.items.get_or_create(key="pune", defaults={"label": "Pune"})
    v, s = form_v
    if default == "expert":
        default = api_as(Role.EXPERT)[1].pk
    r = add_field(s, "qq", type=type, config={**config, "default": default})
    assert r.status_code == 201, r.json()


@pytest.mark.parametrize("type", ["photo", "gps", "calc", "show_answer", "signature"])
def test_a_question_without_a_typed_answer_has_no_default(form_v, add_field, type):
    v, s = form_v
    config = {"formula": "1"} if type == "calc" else {"source": "booking.city"} \
        if type == "show_answer" else {}
    r = add_field(s, "qq", type=type, config={**config, "default": "1"})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_CONFIG"


def test_saved_formula_defaults_become_plain_answers():
    import importlib

    m = importlib.import_module("apps.forms.migrations.0028_plain_defaults")
    assert m.plain("yes_no", "TRUE") is True
    assert m.plain("currency", "200") == 200 and m.plain("number", "-1.5") == -1.5
    assert m.plain("user_picker", "7") == 7 and m.plain("user_picker", "7.5") is None
    assert m.plain("single_choice", '"diesel"') == "diesel"
    assert m.plain("multi_choice", '"a"') == ["a"]
    assert m.plain("short_text", "5") == "5"
    assert m.plain("yes_no", "NOT({timing.late})") is None          # worked out: dropped
    assert m.plain("number", "1 +") is None
    assert m._fixed({"type": "yes_no", "config": {"default": "NOT({timing.late})", "x": 1}}) == \
        {"type": "yes_no", "config": {"x": 1}}
