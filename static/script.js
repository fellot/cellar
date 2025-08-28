// Extract details from uploaded image
document.addEventListener('DOMContentLoaded', function() {
    const extractBtn = document.getElementById('extract-btn');
    if (extractBtn) {
        extractBtn.addEventListener('click', async function() {
            const fileInput = document.getElementById('image');
            const messageEl = document.getElementById('extract-message');
            if (!fileInput || !fileInput.files || fileInput.files.length === 0) {
                messageEl.textContent = 'Please select an image before extracting.';
                messageEl.style.color = '#a00';
                return;
            }
            const formData = new FormData();
            formData.append('image', fileInput.files[0]);
            messageEl.textContent = 'Extracting details…';
            messageEl.style.color = '#555';
            try {
                const resp = await fetch('/extract', {
                    method: 'POST',
                    body: formData
                });
                const data = await resp.json();
                if (!resp.ok) {
                    messageEl.textContent = data.error || 'Extraction failed.';
                    messageEl.style.color = '#a00';
                    return;
                }
                // Populate form fields if values are present
                const fields = ['full_name','country_region','vintage','drinking_window','peak_year','food_pairing_notes','meal','style','grapes'];
                fields.forEach(function(field) {
                    const input = document.getElementById(field);
                    if (input && data[field]) {
                        input.value = data[field];
                    }
                });
                messageEl.textContent = 'Extraction complete. Review the values below.';
                messageEl.style.color = '#155724';
            } catch (err) {
                messageEl.textContent = 'An error occurred during extraction.';
                messageEl.style.color = '#a00';
            }
        });
    }
});

// Prompt user for consumption note and submit form
function consumePrompt(wineId) {
    const note = prompt('Enter a consumption note (optional, max 500 chars):');
    if (note === null) {
        return; // user cancelled
    }
    if (note.length > 500) {
        alert('Note must not exceed 500 characters.');
        return;
    }
    // Create a form dynamically and submit via POST
    const form = document.getElementById('consume-form');
    form.action = `/consume/${wineId}`;
    form.method = 'POST';
    // Clear previous inputs
    form.innerHTML = '';
    const noteInput = document.createElement('input');
    noteInput.type = 'hidden';
    noteInput.name = 'note';
    noteInput.value = note;
    form.appendChild(noteInput);
    form.submit();
}