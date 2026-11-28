'use strict';
'require view';
'require fs';
'require ui';

const controller = '/usr/sbin/hh-firmware-update';
const upload = '/tmp/hh-firmware-upload.bin';

function control(action) {
	return fs.exec(controller, [action]).then(function(result) {
		if (result.code !== 0)
			throw new Error((result.stderr || result.stdout || _('Firmware operation failed.')).trim());

		return (result.stdout || '').trim();
	});
}

function operation(button, busy, run) {
	button.disabled = true;
	ui.showModal(busy, [E('p', { 'class': 'spinning' }, busy)]);

	return run().catch(function(error) {
		ui.hideModal();
		button.disabled = false;
		ui.addNotification(null, E('p', {}, error.message));
	});
}

return view.extend({
	load: function() {
		return control('status');
	},

	render: function(output) {
		const lines = output.split('\n');
		const state = lines[0];
		const content = [E('h2', {}, _('HH4000 Firmware'))];
		const writable = L.hasViewPermission();

		if (state === 'unavailable') {
			content.push(E('p', {}, _('Install the firmware trial bootstrap using the HH4000 maintenance procedure to enable uploads.')));
		}
		else if (state === 'trial') {
			content.push(
				E('p', {}, _('The uploaded image is running on a trial boot. Confirm within three minutes of boot to keep it. An unconfirmed image will revert on reboot.')),
				E('button', {
					'class': 'btn cbi-button-action',
					'disabled': writable ? null : 'disabled',
					'click': function(ev) {
						return operation(ev.currentTarget, _('Confirming firmware?'), function() {
							return control('confirm').then(function() { window.location.reload(); });
						});
					}
				}, _('Keep running firmware'))
			);
		}
		else if (state === 'pending') {
			content.push(E('p', {}, _('The router is rebooting into the trial image.')));
			ui.awaitReconnect();
		}
		else if (state === 'idle' || state === 'staged') {
			content.push(
				E('p', {}, _('Upload a trusted HH4000 firmware.hh4000 build. Settings and installed packages stay on the separate data volume.')),
				E('button', {
					'class': 'btn cbi-button-action',
					'disabled': writable ? null : 'disabled',
					'click': function(ev) {
						const button = ev.currentTarget;
						return ui.uploadFile(upload, button).then(function() {
							return operation(button, _('Staging firmware?'), function() {
								return control('stage').then(function() { window.location.reload(); });
							});
						});
					}
				}, _('Upload firmware'))
			);
			if (state === 'staged') {
				content.push(
					E('p', {}, [_('Staged SHA-256'), ' ', E('code', {}, lines[1])]),
					E('button', {
						'class': 'btn cbi-button-action',
						'disabled': writable ? null : 'disabled',
						'click': function(ev) {
							return operation(ev.currentTarget, _('Rebooting for firmware trial?'), function() {
								return control('trial').then(function() {
									ui.awaitReconnect();
								});
							});
						}
					}, _('Reboot and try staged firmware'))
				);
			}
		}

		return E('div', {}, content);
	},

	handleSave: null,
	handleSaveApply: null,
	handleReset: null
});
