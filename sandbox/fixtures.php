<?php
defined( 'ABSPATH' ) || exit;
if ( ! defined( 'WP_CLI' ) || 'local' !== wp_get_environment_type()
    || ! in_array( home_url(), array( 'http://127.0.0.1:8156', 'http://127.0.0.1:8256' ), true ) ) {
    exit( 1 );
}
$markets = array( 'PL' => array( 'PLN', 23, 12 ), 'DE' => array( 'EUR', 19, 5 ), 'TR' => array( 'TRY', 20, 45 ) );
$market = $args[0] ?? 'PL';
if ( ! isset( $markets[ $market ] ) ) {
    WP_CLI::error( 'Unknown market' );
}
if ( ! get_option( 'agentready_configured' ) ) {
    if ( array_sum( (array) wp_count_posts( 'product' ) ) || WC_Shipping_Zones::get_zones() ) {
        WP_CLI::error( 'Expected an empty sandbox' );
    }
    update_option( 'woocommerce_calc_taxes', 'yes' );
    update_option( 'woocommerce_prices_include_tax', 'no' );
    update_option( 'woocommerce_allowed_countries', 'specific' );
    update_option( 'woocommerce_specific_allowed_countries', array_keys( $markets ) );
    if ( class_exists( 'UCPWC_Payments' ) ) {
        update_option( 'ucpwc_simulation_secret', wp_generate_password( 48, false ), false );
    }
    $user = wp_insert_user( array( 'user_login' => 'ar_shopper', 'user_pass' => wp_generate_password( 48 ), 'role' => 'customer' ) );
    if ( is_wp_error( $user ) ) {
        WP_CLI::error( $user );
    }
    foreach ( $markets as $country => list( $currency, $tax, $cost ) ) {
        $zone = new WC_Shipping_Zone();
        $zone->set_zone_name( $country );
        $zone->add_location( $country, 'country' );
        $zone->save();
        $id = $zone->add_shipping_method( 'flat_rate' );
        if ( ! $id ) {
            WP_CLI::error( 'Shipping setup failed' );
        }
        update_option( "woocommerce_flat_rate_{$id}_settings", array( 'cost' => (string) $cost, 'enabled' => 'yes', 'title' => 'AR ' . $country, 'tax_status' => 'taxable' ) );
        WC_Tax::_insert_tax_rate( array(
            'tax_rate_country' => $country, 'tax_rate' => $tax, 'tax_rate_name' => 'AR ' . $country,
            'tax_rate_priority' => 1, 'tax_rate_shipping' => 1, 'tax_rate_class' => '',
        ) );
    }
    update_option( 'agentready_configured', 1 );
}
if ( ! get_option( 'agentready_seeded' ) ) {
    $types = array( 'Tee', 'Hoodie', 'Jacket', 'Sweater', 'Vest', 'Shirt' );
    for ( $i = 1; $i <= 60; $i++ ) {
        $sku = sprintf( 'AR-%03d', $i );
        $existing = wc_get_product_id_by_sku( $sku );
        if ( $existing ) {
            $parent = wc_get_product( $existing );
            if ( ! $parent->is_type( 'variable' ) ) {
                WP_CLI::error( 'Unexpected fixture type' );
            }
        }
        $product = $existing ? $parent : new WC_Product_Variable();
        if ( ! $existing ) {
            $product->set_name( $types[ ( $i - 1 ) % 6 ] . ' ' . $sku );
            $product->set_sku( $sku );
            $size = new WC_Product_Attribute();
            $size->set_name( 'Size' );
            $size->set_options( array( 'S', 'M', 'L' ) );
            $size->set_variation( true );
            $size->set_visible( true );
            $product->set_attributes( array( $size ) );
            $product->save();
        }
        foreach ( array( 'S', 'M', 'L' ) as $index => $value ) {
            if ( $existing && wc_get_product_id_by_sku( "$sku-$value" ) ) {
                continue;
            }
            $item = new WC_Product_Variation();
            $item->set_parent_id( $product->get_id() );
            $item->set_sku( "$sku-$value" );
            $item->set_attributes( array( 'size' => $value ) );
            $item->set_regular_price( (string) ( 10 + $i + $index ) );
            $item->set_manage_stock( true );
            $item->set_stock_quantity( ( $i + $index ) % 11 );
            $item->save();
        }
        WC_Product_Variable::sync( $product->get_id() );
    }
    update_option( 'agentready_seeded', 1 );
}
update_option( 'woocommerce_default_country', $market );
update_option( 'woocommerce_currency', $markets[ $market ][0] );
WP_CLI::success( $market );
