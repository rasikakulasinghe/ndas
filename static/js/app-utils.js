/**
 * NDAS Application Utilities
 * Consolidated utility functions for the NDAS project
 */

(function() {
    'use strict';

    window.NDASUtils = {

        /**
         * Validate form with Bootstrap validation classes
         * @param {HTMLFormElement} form - Form element to validate
         * @returns {boolean} True if form is valid
         */
        validateForm: function(form) {
            if (!form.checkValidity()) {
                form.classList.add('was-validated');
                return false;
            }
            return true;
        },

        /**
         * Setup form validation
         * @param {string} formSelector - CSS selector for forms
         */
        setupFormValidation: function(formSelector = '.needs-validation') {
            const forms = document.querySelectorAll(formSelector);

            Array.from(forms).forEach(form => {
                form.addEventListener('submit', event => {
                    if (!this.validateForm(form)) {
                        event.preventDefault();
                        event.stopPropagation();
                    }
                }, false);
            });
        },

        /**
         * Initialize all NDAS utilities
         */
        init: function() {
            this.setupFormValidation();
        }
    };

    // NOTE: Initialization is called by main.js (NDASApp) to ensure proper order
    // No auto-initialization here to prevent race conditions

})();
