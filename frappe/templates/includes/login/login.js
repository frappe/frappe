// login.js
// don't remove this line (used in test)

window.disable_signup = {{ disable_signup and "true" or "false" }};
window.show_footer_on_login = {{ show_footer_on_login and "true" or "false" }};

window.login = {};

window.verify = {};

login.bind_events = function () {
	$(window).on("hashchange", function () {
		login.route();
	});

	$(".form-login").on("submit", function (event) {
		event.preventDefault();
		var args = {};
		args.usr = ($("#login_email").val() || "").trim();
		args.pwd = $("#login_password").val();
		let hasError = false;
		if (!args.usr) {
			login.show_field_error("login_email", {{ _("Email is required.") | tojson }});
			hasError = true;
		}
		if (!args.pwd) {
			login.show_field_error("login_password", {{ _("Password is required.") | tojson }});
			hasError = true;
		}
		if (hasError) return false;
		login.call(args, null, "/api/method/login");
		return false;
	});

	$(".page-card-body input").on("input", function () {
		$(this).closest(".form-group").removeClass("invalid").find(".field-error").text("");
		$(this).closest(".page-card-body").removeClass("invalid").find(".login-error-banner, .login-success-banner").addClass("hidden");
	});

	$(".form-signup").on("submit", function (event) {
		event.preventDefault();
		var args = {};
		args.email = ($("#signup_email").val() || "").trim();
		args.redirect_to = frappe.utils.sanitise_redirect(frappe.utils.get_url_arg("redirect-to"));
		args.full_name = frappe.utils.xss_sanitise(($("#signup_fullname").val() || "").trim());
		if (!args.email || !validate_email(args.email)) {
			login.show_field_error("signup_email", {{ _("Please enter a valid email.") | tojson }});
			return false;
		}
		if (!args.full_name) {
			login.show_field_error("signup_fullname", {{ _("Full name is required.") | tojson }});
			return false;
		}
		login.call(args, null, "/api/method/frappe.core.doctype.user.user.sign_up");
		return false;
	});

	$(".form-forgot").on("submit", function (event) {
		event.preventDefault();
		var args = {};
		args.user = ($("#forgot_email").val() || "").trim();
		if (!args.user || !validate_email(args.user)) {
			login.show_field_error("forgot_email", {{ _("Invalid Email.") | tojson }});
			return false;
		}
		login.call(args, null, "/api/method/frappe.core.doctype.user.user.reset_password");
		return false;
	});

	$("#forgot_email").on("input", function () {
		$(".btn-forgot").text({{ _("Send Link") | tojson }}).prop("disabled", !$(this).val().trim());
	});

	$("#login_with_email_link_email").on("input", function () {
		$(".form-login-with-email-link .btn-login-with-email-link")
			.text({{ _("Send login link") | tojson }}).prop("disabled", false);
		$("section.for-login-with-email-link .resend-link").addClass("hidden");
	});

	$(".form-login-with-email-link").on("submit", function (event) {
		event.preventDefault();
		var args = {};
		args.email = ($("#login_with_email_link_email").val() || "").trim();
		args.redirect_to = frappe.utils.sanitise_redirect(frappe.utils.get_url_arg("redirect-to"));
		if (!args.email || !validate_email(args.email)) {
			login.show_field_error("login_with_email_link_email", {{ _("Invalid Email.") | tojson }});
			return false;
		}
		login.call(args, null, "/api/method/frappe.www.login.send_login_link").then(() => {
			login.show_success_banner({{ _("Please check your email.") | tojson }});
			$("section:visible .resend-link").removeClass("hidden");
			login.set_status({{ _("Sent") | tojson }});
			$("section:visible .btn-login-with-email-link").prop("disabled", true);
		}).catch(() => {
			login.set_status({{ _("Send login link") | tojson }}, 'blue');
		});

		return false;
	});

	$("#signup_fullname, #signup_email").on("input", function () {
		var name = $("#signup_fullname").val().trim();
		var email = $("#signup_email").val().trim();
		$(".form-signup .btn-signup").text({{ _("Create Account") | tojson }}).prop("disabled", !(name && email));
	});

	$(".btn-resend-link").on("click", function (e) {
		e.preventDefault();
		$(".form-login-with-email-link").trigger("submit");
	});

	$(".toggle-password").click(function () {
		var input = $($(this).attr("toggle"));
		var isPassword = input.attr("type") == "password";
		input.attr("type", isPassword ? "text" : "password");
		$(this).find("use").attr("href", isPassword ? "#icon-eye-off" : "#icon-eye");
	});

	{% if ldap_settings and ldap_settings.enabled %}
	$(".btn-ldap-login").on("click", function () {
		var args = {};
		args.usr = ($("#login_email").val() || "").trim();
		args.pwd = $("#login_password").val();
		if (!args.usr || !args.pwd) {
			login.set_status({{ _("Both login and password required") | tojson }}, 'red');
			return false;
		}
		login.call(args, null, "/api/method/{{ ldap_settings.method }}");
		return false;
	});
	{% endif %}
}


login.route = function () {
	var route = window.location.hash.slice(1);
	if (!route) route = "login";
	route = route.replaceAll("-", "_");
	login[route]();
}

login.reset_sections = function (hide) {
	if (hide || hide === undefined) {
		$("section.for-login").toggle(false);
		$("section.for-email-login").toggle(false);
		$("section.for-forgot").toggle(false);
		$("section.for-login-with-email-link").toggle(false);
		$("section.for-signup").toggle(false);
		var $forms = $(".form-forgot, .form-signup, .form-login-with-email-link");
		$forms.find("input:not([type='submit'])").val("");
		$forms.find(".page-card-body").removeClass("invalid");
		$forms.find(".form-group").removeClass("invalid").find(".field-error").text("");
		$forms.find(".login-error-banner, .login-success-banner").addClass("hidden");
		$(".es-button[aria-busy]").removeAttr("aria-busy");
		$(".form-forgot .btn-forgot").prop("disabled", true).text({{ _("Send Link") | tojson }});
		$(".form-signup .btn-signup").prop("disabled", true).text({{ _("Create Account") | tojson }});
		$(".form-login-with-email-link .btn-login-with-email-link").prop("disabled", false).text({{ _("Send login link") | tojson }});
		$(".btn-login-option.btn-login-with-email-link").prop("disabled", false);
		$("section.for-login-with-email-link .resend-link").addClass("hidden");
	}
	$('section:not(.signup-disabled) .indicator').each(function () {
		$(this).removeClass().addClass('indicator').addClass('blue')
			.text($(this).attr('data-text'));
	});
}

login.login = function () {
	login.reset_sections();
	$(".for-login").toggle(true);
}

login.email = function () {
	login.reset_sections();
	$(".for-email-login").toggle(true);
	$("#login_email").focus();
}

login.steptwo = function () {
	login.reset_sections();
	$(".for-login").toggle(true);
	$("#login_email").focus();
}

login.forgot = function () {
	login.reset_sections();
	if ($("#login_email").val()) {
		$("#forgot_email").val($("#login_email").val());
		$(".btn-forgot").prop("disabled", false);
	}
	$(".for-forgot").toggle(true);
	$("#forgot_email").focus();
}

login.login_with_email_link = function () {
	login.reset_sections();
	if ($("#login_email").val()) {
		$("#login_with_email_link_email").val($("#login_email").val());
	}
	$(".for-login-with-email-link").toggle(true);
	$("#login_with_email_link_email").focus();
}

login.signup = function () {
	login.reset_sections();
	$(".for-signup").toggle(true);
	$("#signup_fullname").focus();
}


// Login
login.call = function (args, callback, url) {
	login.show_loading();

	return frappe.call({
		type: "POST",
		url: url,
		args: args,
		callback: callback,
		freeze: true,
		silent: true,
		statusCode: login.login_handlers
	});
}

login.show_loading = function () {
	var $btn = $(document.activeElement).filter('section:visible .es-button[data-variant="solid"]');
	if (!$btn.length) {
		$btn = $('section:visible .es-button[data-variant="solid"]').first();
	}
	$btn.not("[aria-busy]").each(function () {
		$(this)
			.data("label", $(this).text().trim())
			.attr("aria-busy", "true")
			.html('<span class="es-spinner" aria-hidden="true"></span>');
	});
};

login.hide_loading = function () {
	$('.es-button[aria-busy="true"]').each(function () {
		$(this).removeAttr("aria-busy").text($(this).data("label") || "");
	});
};

login.set_status = function (message, color) {
	var $btn = $('section:visible .es-button[aria-busy="true"]');
	if (!$btn.length) {
		$btn = $('section:visible .es-button[data-variant="solid"]').first();
	}
	$btn.removeAttr("aria-busy").text(message);
	if (color == "red") {
		$('section:visible .page-card-body').addClass("invalid");
	}
}

login.show_field_error = function (input_id, message) {
	var $formGroup = $("#" + input_id).closest(".form-group");
	$formGroup.addClass("invalid").find(".field-error").text(message);
};

login.show_error_banner = function (message) {
	$("section:visible .login-success-banner").addClass("hidden");
	$("section:visible .login-error-banner").removeClass("hidden").find(".es-alert__title").text(message);
};

/**
 * @param {string|object} message - text to show, or a response object to read server messages from
 */
login.show_success_banner = function (message) {
	if (typeof message === "object") message = get_server_message(message);
	$("section:visible .login-error-banner").addClass("hidden");
	$("section:visible .login-success-banner").removeClass("hidden").find(".es-alert__title").text(message);
};

login.set_invalid = function (message) {
	$(".login-content.page-card").addClass('invalid-login');
	setTimeout(() => {
		$(".login-content.page-card").removeClass('invalid-login');
	}, 500)
	if ($("section.for-forgot").is(":visible")) {
		login.hide_loading();
		login.show_error_banner(message);
		return;
	}
	if ($("section.for-login-with-email-link").is(":visible")) {
		login.show_error_banner(message);
		return;
	}
	login.hide_loading();
	if ($("#twofactor_div").is(":visible")) {
		login.show_field_error("login_token", message);
		$("#login_token").focus().select();
		return;
	}
	$("section:visible .page-card-body").addClass("invalid");
	if ($("section:visible .login-error-banner").length) {
		login.show_error_banner(message);
	} else {
		login.set_status(message, 'red');
	}
	$("#login_password").focus();
}

login.login_handlers = (function () {
	var get_error_handler = function (default_message) {
		return function (xhr, data) {
			if (xhr.responseJSON) {
				data = xhr.responseJSON;
			}

			var message = get_server_message(data, true) || default_message;
			if ($("#twofactor_div").is(":visible") && typeof data?.message === "string" && data.message) {
				message = get_server_message(data, true) || data.message;
			}
			login.set_invalid(message);
			if (message !== default_message) {
				login.reset_sections(false);
			}
		};
	}

	var login_handlers = {
		200: function (data) {
			if (data.message == 'Logged In') {
				login.set_status({{ _("Success") | tojson }}, 'green');
				document.body.innerHTML = `{% include "templates/includes/splash_screen.html" %}`;
				window.location.href = frappe.utils.sanitise_redirect(frappe.utils.get_url_arg("redirect-to")) || data.home_page;
			} else if (data.message == 'Password Reset') {
				login.set_status({{ _("Reset link emailed") | tojson }}, 'green');
			} else if (data.message == "No App") {
				login.set_status({{ _("Success") | tojson }}, 'green');
				if (localStorage) {
					var last_visited =
						localStorage.getItem("last_visited")
						|| frappe.utils.sanitise_redirect(frappe.utils.get_url_arg("redirect-to"));
					localStorage.removeItem("last_visited");
				}

				if (data.redirect_to) {
					window.location.href = frappe.utils.sanitise_redirect(data.redirect_to);
				}

				if (last_visited && last_visited != "/login") {
					window.location.href = last_visited;
				} else {
					window.location.href = data.home_page;
				}
			} else if (window.location.hash === '#forgot') {
				// Always show the same message regardless of whether the account
				// exists or not, to prevent username enumeration (CWE-204).
				login.set_status({{ _("Sent") | tojson }}, 'green');
				login.show_success_banner(data);
			} else if (window.location.hash === '#signup') {
				if (cint(data.message[0]) == 0) {
					login.hide_loading();
					login.show_error_banner(data.message[1]);
				} else {
					login.set_status({{ _("Success") | tojson }}, 'green');
					login.show_success_banner(data.message[1]);
				}
			}

			//OTP verification
			if (data.verification && data.message != 'Logged In') {
				login.set_status({{ _("Success") | tojson }}, 'green');

				if (data.tmp_id) {
					document.cookie = "tmp_id=" + data.tmp_id;
				}
				show_verification(data.verification);
			}
		},
		401: get_error_handler({{ _("Invalid credentials, try again.") | tojson }}),
		417: get_error_handler({{ _("Oops! Something went wrong.") | tojson }}),
		429: get_error_handler({{ _("Too many requests. Please try again later.") | tojson }}),
		500: get_error_handler({{ _("Something went wrong.") | tojson }}),
	};

	return login_handlers;
})();

const show_verification = function (verification) {
	if (verification.method == 'OTP App') {
		continue_otp_app(verification.setup, verification.qrcode, verification.otp_secret, verification.totp_uri);
	} else if (verification.method == 'SMS') {
		continue_sms(verification.setup, verification.prompt);
	} else if (verification.method == 'Email') {
		continue_email(verification.setup, verification.prompt);
	}
}

frappe.ready(function () {

	login.bind_events();
	if (window.show_footer_on_login) {
		$("body .web-footer").show();
	}

	$(".form-signup, .form-forgot, .form-login-with-email-link").removeClass("hide");
	{% if login_link_verification %}
	login.from_login_link = true;
	show_verification({{ login_link_verification | tojson }});
	{% endif %}
	login.show_signed_in_accounts();
	$(document).trigger('login_rendered');
});

login.show_signed_in_accounts = async function () {
	if (!frappe.multi_account.is_enabled()) return;
	const accounts = await frappe.multi_account.list();
	if (!accounts.length) return;
	frappe.multi_account.show_list($(".signed-in-accounts-list"), accounts);
	$(".signed-in-accounts").removeClass("hidden");
};

var verify_token = function (event) {
	$(".form-verify").on("submit", function (eventx) {
		eventx.preventDefault();
		var args = {};
		args.otp = $("#login_token").val().replace(/\s/g, "");
		if (!login.from_login_link) {
			args.tmp_id = frappe.get_cookie('tmp_id');
		}
		if (!args.otp) {
			{# striptags is used to remove newlines, e is used for escaping #}
			frappe.msgprint("{{ _('Login token required') | striptags | e }}");
			return false;
		}
		login.call(args, null, "/api/method/login");
		return false;
	});
}

let otp_logo;

const request_otp = function (opts) {
	otp_logo = otp_logo || $('.login-content:visible .app-logo').attr('src');
	opts = Object.assign({
		title: {{ _("Verification") | tojson }},
		label: {{ _("Verification Code") | tojson }},
		button: {{ _("Verify") | tojson }},
	}, opts);
	$('.login-content').empty();
	$('.login-content:visible').append(
		`<div class="page-card-head flex flex-col items-start gap-4 text-left">
			<img class="app-logo" alt="">
			<div class="page-card-head-text flex flex-col gap-1.5 w-full">
				<h4 class="otp-title text-3xl-bold text-ink-gray-9 w-full mt-0 mb-0"></h4>
				<p class="otp-subtitle page-card-subtitle text-p-base text-ink-gray-6 mb-0"></p>
			</div>
		</div>
		<div id="twofactor_div">
			<form class="form-verify flex flex-col gap-8">
				<div class="page-card-body flex flex-col gap-5">
					<div id="otp_div" class="flex flex-col gap-4 text-p-base text-ink-gray-6"></div>
					<div class="form-group flex flex-col items-start gap-1.5 mb-0">
						<label class="text-base text-ink-gray-5 w-full mb-0" for="login_token"></label>
						<input type="text" id="login_token" autocomplete="one-time-code" inputmode="numeric" class="form-control" placeholder="123456" required="">
						<p class="field-error text-base text-ink-red-8 mb-0" role="alert"></p>
					</div>
				</div>
				<button class="es-button w-full" data-variant="solid" id="verify_token"></button>
			</form>
		</div>`
	);
	$('.login-content:visible .app-logo').attr('src', otp_logo).toggle(!!otp_logo);
	$('.login-content:visible .otp-title').text(opts.title);
	$('.login-content:visible .otp-subtitle').text(opts.subtitle || '').toggle(!!opts.subtitle);
	$('#twofactor_div label[for="login_token"]').text(opts.label);
	$('#verify_token').text(opts.button);
	$('#login_token').on('input', function () {
		$(this).closest('.form-group').removeClass('invalid').find('.field-error').text('');
	});
	// add event handler for submit button
	verify_token();
	$("#login_token").get(0)?.focus();
}

const otp_step = function (title, ...notes) {
	const $head = $('<div>').append($('<p class="otp-step-title">').text(title), notes);
	return $('<li>').append($head);
}

const otp_note = function (text, extra_class) {
	return $('<p class="otp-step-note">').addClass(extra_class || '').text(text);
}

const continue_otp_app = function (setup, qrcode, otp_secret, totp_uri) {
	if (qrcode) {
		const on_phone = window.matchMedia('(max-width: 575.98px)').matches;
		request_otp({
			title: on_phone ? {{ _("Two-factor setup") | tojson }} : {{ _("Set up two-factor authentication") | tojson }},
			subtitle: {{ _("Link an authenticator app to finish signing in.") | tojson }},
			label: {{ _("Enter the 6-digit code the app shows") | tojson }},
			button: {{ _("Finish and sign in") | tojson }},
		});

		const $open_app = otp_step(
			{{ _("Open an authenticator app") | tojson }},
			otp_note({{ _("Google Authenticator, 1Password, or Apple Passwords. Install one if you don't have it.") | tojson }}, 'otp-on-desktop'),
			otp_note({{ _("Google Authenticator, 1Password, or Apple Passwords.") | tojson }}, 'otp-on-phone')
		);

		const $add_account = otp_step(
			{{ _("Add this account to the app") | tojson }},
			otp_note({{ _("In the app, tap + and scan the code. A camera app can't read it.") | tojson }}, 'otp-on-desktop')
		);
		if (totp_uri) {
			$add_account.append(
				$('<a class="es-button w-full otp-on-phone" data-variant="outline" data-size="md">')
					.attr('href', totp_uri)
					.text({{ _("Open authenticator app") | tojson }})
			);
		}
		const $qrcode = $('<img class="otp-qr-code otp-on-desktop">').attr({
			src: "data:image/svg+xml;base64," + qrcode,
			alt: {{ _("QR code to scan with your authenticator app") | tojson }},
		});
		const $side = $('<div class="otp-setup-side otp-on-desktop">').append($qrcode);
		// iPadOS also reports "Mac"
		const on_mac = /Mac/.test(navigator.platform) && navigator.maxTouchPoints < 2;
		if (totp_uri && on_mac) {
			$side.append(
				$('<a class="otp-side-link">').attr('href', totp_uri).text({{ _("Use an app on this Mac") | tojson }})
			);
		}
		if (otp_secret) {
			const copy_label = {{ _("Copy") | tojson }};
			const $manual = $('<details class="otp-manual">').append(
				$('<summary>').text(on_phone ? {{ _("Or use a setup key") | tojson }} : {{ _("Can't scan? Use a setup key") | tojson }}),
				$('<div class="otp-manual-key">').append(
					$('<code class="otp-setup-key" dir="ltr">').append(otp_secret.match(/.{1,4}/g).map((chunk) => $('<span>').text(chunk))),
					$('<button type="button" class="es-button" data-variant="ghost">').text(copy_label).on('click', function () {
						const $btn = $(this);
						frappe.utils.copy_to_clipboard(otp_secret);
						$btn.text({{ _("Copied") | tojson }});
						setTimeout(() => $btn.text(copy_label), 2000);
					})
				)
			);
			$manual.prop('open', on_phone && !totp_uri);
			(on_phone ? $add_account : $side).append($manual);
		}
		$add_account.append($side);

		const $enter_code = $('<li>').append(
			$('<div>').append(
				$('#twofactor_div label[for="login_token"]').attr('class', 'otp-step-title'),
				otp_note({{ _("This is a new code, not the one sent to your email.") | tojson }})
			),
			$('#twofactor_div .form-group')
		);

		$('#otp_div').append($('<ol class="otp-steps">').append($open_app, $add_account, $enter_code));

		const $submit = $('#verify_token').prop('disabled', true);
		$('#login_token').attr('placeholder', '000 000').removeAttr('required').on('input', function () {
			$submit.prop('disabled', this.value.replace(/\D/g, '').length < 6);
		});
		$("#login_token").get(0)?.focus();
	} else if (setup) {
		request_otp({ label: {{ _("6-digit code from your authenticator app") | tojson }} });
	} else {
		request_otp();
		$('#otp_div').append(
			$('<div>').attr('id', 'qr_info').text({{ _("OTP setup using OTP App was not completed. Please contact Administrator.") | tojson }})
		);
	}
}

var continue_sms = function (setup, prompt) {
	request_otp();
	var sms_div = $('<div></div>');

	if (setup) {
		sms_div.append(prompt)
		$('#otp_div').prepend(sms_div);
	} else {
		direction = $('<div>').attr('id', 'qr_info').html(prompt || {{ _("SMS was not sent. Please contact Administrator.") | tojson }});
		sms_div.append(direction);
		$('#otp_div').prepend(sms_div)
	}
}

var continue_email = function (setup, prompt) {
	request_otp();
	var email_div = $('<div></div>');

	if (setup) {
		email_div.append(prompt)
		$('#otp_div').prepend(email_div);
	} else {
		var direction = $('<div>').attr('id', 'qr_info').html(prompt || {{ _("Verification code email not sent. Please contact Administrator.") | tojson }});
		email_div.append(direction);
		$('#otp_div').prepend(email_div);
	}
}

function get_server_message(data, is_error = false) {
	return JSON.parse(data?._server_messages || "[]")
		.map((m) => JSON.parse(m))
		.filter((m) => !!m.raise_exception === is_error)
		.map((m) => m.message)
		.join("<br>");
}

login.route();
