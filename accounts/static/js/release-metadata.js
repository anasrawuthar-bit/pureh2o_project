(() => {
    const picker = document.getElementById('releaseMetadata');
    const status = document.getElementById('releaseMetadataStatus');
    const fields = picker.form.elements;
    const targets = new Map([
        ['com.corezyn.pureh2o', 'customer'],
        ['com.corezyn.pureh2o.admin', 'admin'],
    ]);
    let revision = 0;

    async function importMetadata() {
        const current = ++revision;
        const file = picker.files[0];
        const apk = fields.apk_file.files[0];
        if (!file) {
            picker.setCustomValidity('');
            status.textContent = 'Select the output-metadata.json from the same build as the APK.';
            return;
        }

        picker.setCustomValidity('Reading build metadata.');
        try {
            if (file.size > 1024 * 1024) throw new Error('Select a Gradle metadata file under 1 MB.');
            const metadata = JSON.parse(await file.text());
            if (current !== revision) return;
            const target = targets.get(metadata?.applicationId);
            if (!target) throw new Error('The package ID does not match the Pure H2O customer or admin app.');
            const outputs = Array.isArray(metadata.elements) ? metadata.elements : [];
            const output = apk
                ? outputs.find(item => item?.outputFile === apk.name)
                : outputs.length === 1 ? outputs[0] : null;
            if (!output) throw new Error('Select the APK named in the metadata to identify the build output.');
            if (typeof output.versionName !== 'string' || !output.versionName.trim() ||
                !Number.isInteger(output.versionCode) || output.versionCode < 1) {
                throw new Error('The metadata must contain a version name and a positive version code.');
            }
            fields.app_type.value = target;
            fields.version_name.value = output.versionName;
            fields.version_code.value = output.versionCode;
            status.textContent = [metadata.applicationId, metadata.variantName, output.outputFile].filter(Boolean).join(' · ');
            picker.setCustomValidity('');
        } catch (error) {
            if (current !== revision) return;
            const message = error instanceof SyntaxError ? 'Select a valid output-metadata.json file.' : error.message;
            status.textContent = message;
            picker.setCustomValidity(message);
        }
    }

    picker.addEventListener('change', importMetadata);
    fields.apk_file.addEventListener('change', importMetadata);
})();
