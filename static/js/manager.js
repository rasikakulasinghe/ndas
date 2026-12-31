/**
 * Manager.js - behaviour of the list pages
 * Part of NDAS (Neonatal Development Assessment System)
 *
 * Search boxes and the jump button belong to the templates and event-handlers.js.
 */

// Clean up animations when page is restored from cache (back button)
window.addEventListener('pageshow', function(event) {
    if (event.persisted) {
        // Reset all button states
        $('.btn[href]').each(function() {
            const $btn = $(this);
            if ($btn.prop('disabled') || $btn.find('.fa-spinner').length > 0) {
                // Restore button from loading state
                $btn.prop('disabled', false);
                const icon = $btn.data('original-icon') || '<i class="fas fa-eye" style="font-size: 1.1rem"></i>';
                $btn.html(icon);
            }
        });

        // Reset pagination links
        $('.pagination .page-link').each(function() {
            const $link = $(this);
            if ($link.find('.fa-spinner').length > 0) {
                $link.html($link.data('original-content') || $link.text());
            }
        });
    }
});

document.addEventListener('DOMContentLoaded', function() {
    if (typeof $ === 'undefined') {
        console.error('❌ jQuery not available on the list page');
        return;
    }

    // Smaller tables on narrow screens
    function handleTableResponsiveness() {
        $('.table-responsive table').toggleClass('table-sm', $(window).width() < 768);
    }
    handleTableResponsiveness();
    $(window).on('resize', handleTableResponsiveness);

    // Add loading states to direct action buttons
    // Use .off() first to prevent duplicate handlers on back navigation
    $('.btn[href]').off('click.loading').on('click.loading', function(e) {
        const $btn = $(this);

        // Store original content for restoration
        if (!$btn.data('original-icon')) {
            $btn.data('original-icon', $btn.html());
        }
        const originalText = $btn.data('original-icon');

        if ($btn.attr('href').includes('delete') ||
            $btn.attr('href').includes('confirm')) {
            return;
        }

        // Prevent multiple clicks
        if ($btn.prop('disabled')) {
            e.preventDefault();
            return false;
        }

        $btn.html('<i class="fas fa-spinner fa-spin"></i>');
        $btn.prop('disabled', true);

        // Fallback restoration (should not be needed if navigation succeeds)
        setTimeout(function() {
            $btn.html(originalText);
            $btn.prop('disabled', false);
        }, 3000);
    });

    // Loading state for pagination links
    $('.pagination .page-link').off('click.pagination').on('click.pagination', function(e) {
        if ($(this).parent().hasClass('disabled')) {
            e.preventDefault();
            return false;
        }

        const $link = $(this);
        const originalContent = $link.html();
        $link.html('<i class="fas fa-spinner fa-spin"></i>');

        // Restore if navigation fails (fallback)
        setTimeout(() => {
            $link.html(originalContent);
        }, 3000);
    });

    // Loading state for menu items
    $('.dropdown-item[href]').off('click.dropdown').on('click.dropdown', function(e) {
        const $item = $(e.target);
        const originalText = $item.html();
        $item.html('<i class="fas fa-spinner fa-spin mr-2"></i>Loading...');

        // Restore after timeout (fallback)
        setTimeout(() => {
            $item.html(originalText);
        }, 3000);
    });

    // Enter in the page number box
    const pageJumpInput = document.getElementById('pageJump');
    if (pageJumpInput) {
        pageJumpInput.addEventListener('keypress', function(e) {
            if (e.key === 'Enter') {
                jumpToPage(pageJumpInput);
            }
        });
    }

    $('.fas.fa-circle.text-success').addClass('pulse');

    const style = document.createElement('style');
    style.textContent = `
        .pulse {
            animation: pulse 2s infinite;
        }

        @keyframes pulse {
            0% { opacity: 1; }
            50% { opacity: 0.7; }
            100% { opacity: 1; }
        }

        .table-responsive {
            transition: all 0.3s ease;
            overflow: visible !important;
        }

        .btn:disabled {
            opacity: 0.6;
        }

        .dropdown-item:hover {
            transition: background-color 0.2s ease;
        }

        .empty-state {
            padding: 2rem;
        }

        .badge-sm {
            font-size: 0.7em;
            padding: 0.2em 0.4em;
        }
    `;
    document.head.appendChild(style);

    function jumpToPage(pageInput) {
        const pageNumber = parseInt(pageInput.value);
        const maxPages = parseInt(pageInput.getAttribute('max'));

        if (isNaN(pageNumber) || pageNumber < 1 || pageNumber > maxPages) {
            // Show error feedback
            pageInput.classList.add('is-invalid');
            setTimeout(() => {
                pageInput.classList.remove('is-invalid');
            }, 2000);
            return;
        }

        // Navigate to the page
        const currentUrl = new URL(window.location);
        currentUrl.searchParams.set('page', pageNumber);
        window.location.href = currentUrl.toString();
    }
});
