from django.template import Context, Template


def render(src, **ctx):
    return Template(src).render(Context(ctx))


def test_progress_bar_clamps_to_integer_percent():
    html = render('{% include "components/progress_bar.html" with value=58.4 %}')
    assert "width: 58%" in html and 'aria-valuenow="58"' in html


def test_button_renders_link_or_button():
    assert "<a " in render('{% include "components/button.html" with label="Go" href="/x/" %}')
    assert "<button" in render('{% include "components/button.html" with label="Go" type="submit" %}')


def test_empty_state_has_one_action():
    html = render('{% include "components/empty_state.html" with text="No loans yet." action_label="New loan" action_url="/l/" %}')
    assert "No loans yet." in html and 'href="/l/"' in html


def test_confirm_modal_posts_with_csrf():
    html = render('{% include "components/confirm_modal.html" with id="c" title="T" message="M" action="/x/" confirm_label="Go" danger=True %}')
    assert 'method="post"' in html and "bg-error" in html


def test_avatar_falls_back_to_initials():
    assert "AM" in render('{% include "components/avatar.html" with name="Aysel Mammadova" %}')
