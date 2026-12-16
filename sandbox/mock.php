<?php
defined( 'ABSPATH' ) || exit;
if ( 'local' !== wp_get_environment_type() ) {
    return;
}
add_filter( 'pre_option_woocommerce_coming_soon', static fn() => 'no' );
add_filter( 'pre_wp_mail', '__return_false' );
add_filter( 'pre_option_ucpwc_stripe_secret_key', '__return_empty_string' );
add_filter( 'pre_option_woocommerce_stripe_settings', '__return_empty_array' );
add_filter( 'woocommerce_payment_gateways', static function () {
    class AgentReady_Mock extends WC_Payment_Gateway {
        public function __construct() {
            $this->id = 'agentready_mock';
            $this->title = __( 'Simulated payment', 'agentready' );
            $this->enabled = 'yes';
        }
        public function process_payment( $order_id ) {
            $order = wc_get_order( $order_id );
            if ( ! $order || ! $order->needs_payment() || ! apply_filters( 'agentready_mock_allowed', true ) ) {
                return array( 'result' => 'failure' );
            }
            $order->payment_complete();
            return array( 'result' => 'success', 'redirect' => $this->get_return_url( $order ) );
        }
    }
    return array( 'AgentReady_Mock' );
}, PHP_INT_MAX );
