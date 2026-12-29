/**
 * NDAS Main Application JavaScript
 * Consolidated initialization and coordination of all components
 * Version: 3.0 - Optimized with reduced logging
 */

(function() {
    'use strict';

    const DEBUG = false; // Set to true to enable detailed logging

    // Single centralized initialization manager
    const NDASApp = {
        initialized: false,

        /**
         * Initialize all NDAS application components in correct order
         */
        init: function() {
            if (this.initialized) {
                if (DEBUG) console.warn('NDASApp already initialized, skipping');
                return;
            }

            // Check critical dependencies
            if (!this.checkDependencies()) {
                console.error('❌ Critical dependencies missing, initialization aborted');
                return;
            }

            // Initialize components in dependency order
            this.initBootstrapComponents();
            this.initHTMXIntegration();

            // Initialize utilities if available
            if (window.NDASUtils && typeof window.NDASUtils.init === 'function') {
                window.NDASUtils.init();
            }

            this.initialized = true;
            if (DEBUG) console.log('✅ NDAS Application initialized');
        },

        /**
         * Check if all required dependencies are loaded
         */
        checkDependencies: function() {
            const missing = [];

            if (typeof $ === 'undefined') missing.push('jQuery');
            if (typeof $.fn === 'undefined' || typeof $.fn.modal === 'undefined') missing.push('Bootstrap');

            if (missing.length > 0) {
                console.error('❌ Missing dependencies:', missing.join(', '));
                return false;
            }

            return true;
        },

        /**
         * Initialize Bootstrap components (single source of truth)
         * @param {Element} [root] - Only this element and its content; the whole page by default
         */
        initBootstrapComponents: function(root) {
            const $root = $(root || document);
            const within = (selector) => $root.find(selector).addBack(selector);

            try {
                // Initialize tooltips
                if (typeof $.fn.tooltip === 'function') {
                    within('[data-toggle="tooltip"]').tooltip({
                        boundary: 'window',
                        trigger: 'hover'
                    });
                }

                // Initialize popovers
                if (typeof $.fn.popover === 'function') {
                    within('[data-toggle="popover"]').popover();
                }

                // Initialize Select2, but keep a box that already has its own options.
                // "select" is needed: the span that Select2 adds has the class too.
                if (typeof $.fn.select2 === 'function') {
                    within('select.select2:not(.select2-hidden-accessible)').select2();
                }

                if (DEBUG) console.log('✅ Bootstrap components initialized');
            } catch (error) {
                console.error('❌ Bootstrap initialization error:', error);
            }
        },

        /**
         * Setup HTMX integration for dynamic content
         */
        initHTMXIntegration: function() {
            if (typeof htmx === 'undefined') return;

            // htmx:load names each new element. The notification poll swaps every
            // minute, so the rest of the page must not be touched here.
            document.addEventListener('htmx:load', (event) => {
                this.initBootstrapComponents(event.detail.elt);
                if (DEBUG) console.log('✅ New HTMX content initialized');
            });

            if (DEBUG) console.log('✅ HTMX integration configured');
        },

        /**
         * Reinitialize components (for dynamic content)
         */
        reinit: function() {
            this.initBootstrapComponents();
        }
    };

    // Expose globally for access from other scripts
    window.NDASApp = NDASApp;

    // Initialize when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => NDASApp.init());
    } else {
        NDASApp.init();
    }

})();
