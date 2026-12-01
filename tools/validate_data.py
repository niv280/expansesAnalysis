#!/usr/bin/env python3
"""
Transaction Data Validation Script
Checks for gaps and missing data in transaction history
Safe: READ-ONLY, does not modify any files
"""

import os
import pandas as pd
import glob
from datetime import datetime, timedelta
import json

def analyze_date_gaps(df, account_name, min_gap_days=7):
    """
    Analyze date gaps in transaction data
    Returns list of gaps longer than min_gap_days
    """
    if df.empty or 'date' not in df.columns:
        return []
    
    dates = pd.to_datetime(df['date']).sort_values()
    # Remove timezone info if present to avoid comparison issues
    if dates.dt.tz is not None:
        dates = dates.dt.tz_localize(None)
    
    gaps = []
    
    for i in range(len(dates) - 1):
        current_date = dates.iloc[i]
        next_date = dates.iloc[i + 1]
        gap_days = (next_date - current_date).days
        
        if gap_days > min_gap_days:
            gaps.append({
                'account': account_name,
                'gap_start': current_date.strftime('%Y-%m-%d'),
                'gap_end': next_date.strftime('%Y-%m-%d'),
                'gap_days': gap_days
            })
    
    return gaps

def get_date_range_coverage(df):
    """Get the date range covered by the data"""
    if df.empty or 'date' not in df.columns:
        return None, None, 0
    
    dates = pd.to_datetime(df['date'])
    # Remove timezone info if present to avoid comparison issues
    if dates.dt.tz is not None:
        dates = dates.dt.tz_localize(None)
    
    min_date = dates.min()
    max_date = dates.max()
    span_days = (max_date - min_date).days
    
    return min_date, max_date, span_days

def validate_transactions(data_dir='./data', lookback_years=2, min_gap_days=7):
    """
    Main validation function
    
    Args:
        data_dir: Directory containing transaction CSV files
        lookback_years: How many years back to validate
        min_gap_days: Minimum gap in days to report (default 7)
    """
    
    print("\n" + "="*80)
    print("TRANSACTION DATA VALIDATION REPORT")
    print("="*80)
    print(f"Data Directory: {data_dir}")
    print(f"Lookback Period: {lookback_years} years")
    print(f"Reporting gaps larger than: {min_gap_days} days")
    print(f"Analysis Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*80 + "\n")
    
    if not os.path.exists(data_dir):
        print(f"❌ Error: Directory '{data_dir}' does not exist!")
        return
    
    # Get all transaction CSV files
    csv_files = glob.glob(f'{data_dir}/transactions_*.csv')
    
    if not csv_files:
        print(f"❌ No transaction files found in '{data_dir}'")
        return
    
    print(f"Found {len(csv_files)} transaction files\n")
    
    # Calculate date threshold (X years ago)
    threshold_date = datetime.now() - timedelta(days=lookback_years * 365)
    
    all_gaps = []
    account_summaries = []
    
    for csv_file in sorted(csv_files):
        filename = os.path.basename(csv_file)
        
        # Extract account info from filename
        # transactions_leumi_<user>_<account>.csv
        parts = filename.replace('transactions_', '').replace('.csv', '').split('_')
        if len(parts) >= 3:
            company = parts[0]
            username = parts[1]
            account_num = '_'.join(parts[2:])
            account_name = f"{company}_{username}_{account_num}"
        else:
            account_name = filename
        
        try:
            df = pd.read_csv(csv_file, comment='#')
            
            if df.empty:
                print(f"⚠️  {account_name}")
                print(f"    Status: EMPTY FILE")
                print()
                continue
            
            # Get date range
            min_date, max_date, span_days = get_date_range_coverage(df)
            
            if min_date is None:
                print(f"⚠️  {account_name}")
                print(f"    Status: NO DATE COLUMN")
                print()
                continue
            
            # Check if data covers the lookback period
            threshold_date_naive = pd.Timestamp(threshold_date).tz_localize(None)
            coverage_status = "✓" if min_date <= threshold_date_naive else "⚠️"
            
            # Analyze gaps
            gaps = analyze_date_gaps(df, account_name, min_gap_days)
            all_gaps.extend(gaps)
            
            # Filter gaps within lookback period
            # Convert threshold_date to timezone-naive for comparison
            threshold_date_naive = pd.Timestamp(threshold_date).tz_localize(None)
            recent_gaps = [g for g in gaps if pd.to_datetime(g['gap_start']).tz_localize(None) >= threshold_date_naive]
            
            # Print summary
            print(f"{coverage_status}  {account_name}")
            print(f"    Transactions: {len(df):,}")
            print(f"    Date Range:   {min_date.strftime('%Y-%m-%d')} → {max_date.strftime('%Y-%m-%d')} ({span_days} days)")
            print(f"    Oldest Data:  {(datetime.now() - min_date).days} days ago")
            
            if min_date > threshold_date_naive:
                missing_days = (min_date - threshold_date_naive).days
                print(f"    ⚠️  Missing {missing_days} days of history (doesn't go back {lookback_years} years)")
            
            if recent_gaps:
                print(f"    ⚠️  Found {len(recent_gaps)} gap(s) > {min_gap_days} days:")
                for gap in recent_gaps[:5]:  # Show max 5 gaps
                    print(f"       - {gap['gap_start']} → {gap['gap_end']} ({gap['gap_days']} days)")
                if len(recent_gaps) > 5:
                    print(f"       ... and {len(recent_gaps) - 5} more gaps")
            else:
                print(f"    ✓ No significant gaps found")
            
            print()
            
            account_summaries.append({
                'account': account_name,
                'transactions': len(df),
                'min_date': min_date,
                'max_date': max_date,
                'span_days': span_days,
                'gaps_count': len(recent_gaps),
                'covers_lookback': min_date <= threshold_date_naive
            })
            
        except Exception as e:
            print(f"❌ {account_name}")
            print(f"    Error reading file: {e}")
            print()
    
    # Overall Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    total_accounts = len(account_summaries)
    accounts_with_full_coverage = sum(1 for a in account_summaries if a['covers_lookback'])
    accounts_with_gaps = sum(1 for a in account_summaries if a['gaps_count'] > 0)
    total_transactions = sum(a['transactions'] for a in account_summaries)
    
    print(f"Total Accounts:           {total_accounts}")
    print(f"Total Transactions:       {total_transactions:,}")
    print(f"Accounts with Full Coverage: {accounts_with_full_coverage}/{total_accounts}")
    print(f"Accounts with Gaps:       {accounts_with_gaps}/{total_accounts}")
    
    if all_gaps:
        print(f"\nTotal Gaps Found:         {len(all_gaps)}")
        print(f"Largest Gap:              {max(g['gap_days'] for g in all_gaps)} days")
    
    # Recommendations
    print("\n" + "="*80)
    print("RECOMMENDATIONS")
    print("="*80)
    
    needs_attention = []
    
    for account in account_summaries:
        if not account['covers_lookback']:
            needs_attention.append(account['account'])
    
    if needs_attention:
        print("\n⚠️  Accounts that need historical data backfill:")
        for acc in needs_attention:
            print(f"   - {acc}")
        print(f"\n💡 To backfill, update startDate in .config.json for these accounts")
        print(f"   and run the scraper to a test directory first.")
    else:
        print(f"\n✅ All accounts have data covering the full {lookback_years}-year period!")
    
    if accounts_with_gaps > 0:
        print(f"\n⚠️  {accounts_with_gaps} account(s) have gaps > {min_gap_days} days")
        print(f"💡 To fill gaps, update startDate for affected accounts and re-scrape")
    else:
        print(f"\n✅ No significant gaps found in any account!")
    
    print("\n" + "="*80)
    print("Validation complete - No data was modified")
    print("="*80 + "\n")
    
    return account_summaries, all_gaps

if __name__ == "__main__":
    import sys
    
    # Parse command line arguments
    data_dir = './data'
    lookback_years = 2
    min_gap_days = 7
    
    if len(sys.argv) > 1:
        data_dir = sys.argv[1]
    if len(sys.argv) > 2:
        lookback_years = int(sys.argv[2])
    if len(sys.argv) > 3:
        min_gap_days = int(sys.argv[3])
    
    validate_transactions(data_dir, lookback_years, min_gap_days)

