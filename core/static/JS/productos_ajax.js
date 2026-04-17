document.addEventListener('DOMContentLoaded', function() {
    const form = document.querySelector('form[action="add_producto"]') || document.querySelector('form input[name="action"][value="add_producto"]').closest('form');
    if (!form) return;

    form.addEventListener('submit', function(e) {
        e.preventDefault();
        const formData = new FormData(form);
        fetch(window.location.pathname + 'ajax/', {
            method: 'POST',
            headers: {
                'X-CSRFToken': formData.get('csrfmiddlewaretoken'),
            },
            body: formData
        })
        .then(response => response.text())
        .then(html => {
            document.querySelector('tbody').innerHTML = html;
            form.reset();
        })
        .catch(error => {
            alert('Error al agregar producto');
        });
    });
});
