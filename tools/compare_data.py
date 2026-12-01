#!/usr/bin/env python3
"""
Transaction Data Comparison Script
Compares existing data with a fresh scrape to find truly missing transactions
Safe: READ-ONLY, does not modify any files
"""

import os
import pandas as pd
import glob
from datetime import datetime

def compare_account_data(existing_file, fresh_file, account_name):
    """
    Compare two CSV files and find missing transactions
    Returns: missing transactions, extra transactions, statistics
    """
    try:
        existing_df = pd.read_csv(existing_file, comment='#')
        fresh_df = pd.read_csv(fresh_file, comment='#')
    except FileNotFoundError as e:
        return None, None, {'error': str(e)}
    
    # Use identifier as the unique key
    if 'identifier' not in existing_df.columns or 'identifier' not in fresh_df.columns:
        return None, None, {'error': 'Missing identifier column'}
    
    existing_ids = set(existing_df['identifier'].values)
    fresh_ids = set(fresh_df['identifier'].values)
    
    # Find missing transactions (in fresh but not in existing)
    missing_ids = fresh_ids - existing_ids
    missing_txns = fresh_df[fresh_df['identifier'].isin(missing_ids)]
    
    # Find extra transactions (in existing but not in fresh - shouldn't happen but check)
    extra_ids = existing_ids - fresh_ids
    extra_txns = existing_df[existing_df['identifier'].isin(extra_ids)]
    
    stats = {
        'account': account_name,
        'existing_count': len(existing_df),
        'fresh_count': len(fresh_df),
        'missing_count': len(missing_txns),
        'extra_count': len(extra_txns),
        'match_count': len(existing_ids & fresh_ids)
    }
    
    return missing_txns, extra_txns, stats

def compare_directories(existing_dir='./data', fresh_dir='./data_full_test'):
    """
    Compare all transaction files between two directories
    """
    print("\n" + "="*80)
    print("TRANSACTION DATA COMPARISON REPORT")
    print("="*80)
    print(f"Existing Data: {existing_dir}")
    print(f"Fresh Scrape:  {fresh_dir}")
    print(f"Analysis Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*80 + "\n")
    
    if not os.path.exists(existing_dir):
        print(f"❌ Error: Directory '{existing_dir}' does not exist!")
        return
    
    if not os.path.exists(fresh_dir):
        print(f"❌ Error: Directory '{fresh_dir}' does not exist!")
        return
    
    # Get all CSV files from fresh directory
    fresh_files = glob.glob(f'{fresh_dir}/transactions_*.csv')
    
    if not fresh_files:
        print(f"❌ No transaction files found in '{fresh_dir}'")
        print("Run the full scrape first: node src/index.js .config.json data_full_test")
        return
    
    print(f"Found {len(fresh_files)} files to compare\n")
    
    all_stats = []
    total_missing = 0
    total_extra = 0
    accounts_with_missing = []
    
    for fresh_file in sorted(fresh_files):
        filename = os.path.basename(fresh_file)
        existing_file = f'{existing_dir}/{filename}'
        
        # Extract account name
        account_name = filename.replace('transactions_', '').replace('.csv', '')
        
        if not os.path.exists(existing_file):
            print(f"🆕 {account_name}")
            print(f"    This is a NEW account file (not in existing data)")
            print(f"    Transactions in fresh scrape: {len(pd.read_csv(fresh_file, comment='#'))}")
            print()
            continue
        
        missing_txns, extra_txns, stats = compare_account_data(existing_file, fresh_file, account_name)
        
        if stats.get('error'):
            print(f"❌ {account_name}")
            print(f"    Error: {stats['error']}")
            print()
            continue
        
        all_stats.append(stats)
        
        # Status symbol
        if stats['missing_count'] == 0 and stats['extra_count'] == 0:
            status = "✓"
        elif stats['missing_count'] > 0:
            status = "⚠️"
            accounts_with_missing.append(account_name)
            total_missing += stats['missing_count']
        else:
            status = "⚠️"
        
        total_extra += stats['extra_count']
        
        print(f"{status}  {account_name}")
        print(f"    Existing Data: {stats['existing_count']:,} transactions")
        print(f"    Fresh Scrape:  {stats['fresh_count']:,} transactions")
        print(f"    Matching:      {stats['match_count']:,} transactions")
        
        if stats['missing_count'] > 0:
            print(f"    ❌ MISSING:     {stats['missing_count']} transactions found in fresh scrape!")
            
            # Show details of missing transactions
            if not missing_txns.empty:
                missing_txns_sorted = missing_txns.copy()
                if 'date' in missing_txns_sorted.columns:
                    missing_txns_sorted['date'] = pd.to_datetime(missing_txns_sorted['date'])
                    missing_txns_sorted = missing_txns_sorted.sort_values('date')
                    
                    print(f"    Missing transaction dates:")
                    for idx, row in missing_txns_sorted.head(5).iterrows():
                        date_str = row['date'].strftime('%Y-%m-%d') if hasattr(row['date'], 'strftime') else str(row['date'])
                        amount = row.get('chargedAmount', 'N/A')
                        desc = row.get('description', 'N/A')[:40]
                        print(f"       - {date_str}: {amount} ILS - {desc}")
                    
                    if len(missing_txns_sorted) > 5:
                        print(f"       ... and {len(missing_txns_sorted) - 5} more")
                    
                    # Date range of missing transactions
                    min_date = missing_txns_sorted['date'].min()
                    max_date = missing_txns_sorted['date'].max()
                    print(f"    Missing date range: {min_date.strftime('%Y-%m-%d')} → {max_date.strftime('%Y-%m-%d')}")
        
        if stats['extra_count'] > 0:
            print(f"    ⚠️  EXTRA:       {stats['extra_count']} transactions in existing but not in fresh (unusual!)")
        
        if stats['missing_count'] == 0 and stats['extra_count'] == 0:
            print(f"    ✅ Perfect match! No missing transactions.")
        
        print()
    
    # Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    total_accounts = len(all_stats)
    accounts_perfect = sum(1 for s in all_stats if s['missing_count'] == 0 and s['extra_count'] == 0)
    
    print(f"Total Accounts Compared:     {total_accounts}")
    print(f"Perfect Matches:             {accounts_perfect}/{total_accounts}")
    print(f"Accounts with Missing Data:  {len(accounts_with_missing)}/{total_accounts}")
    print(f"Total Missing Transactions:  {total_missing}")
    print(f"Total Extra Transactions:    {total_extra}")
    
    # Recommendations
    print("\n" + "="*80)
    print("RECOMMENDATIONS")
    print("="*80)
    
    if total_missing > 0:
        print(f"\n⚠️  Found {total_missing} missing transactions across {len(accounts_with_missing)} account(s):")
        for acc in accounts_with_missing:
            print(f"   - {acc}")
        
        print(f"\n💡 To fix:")
        print(f"   1. Review the missing transactions above")
        print(f"   2. Backup existing data: cp -r {existing_dir} {existing_dir}.backup")
        print(f"   3. Use the merge script to add missing transactions")
        print(f"   ")
        print(f"   Or manually merge specific files:")
        for acc in accounts_with_missing:
            print(f"      cat {fresh_dir}/transactions_{acc}.csv >> {existing_dir}/transactions_{acc}.csv")
    else:
        print("\n✅ Excellent! No missing transactions found!")
        print("   Your existing data is complete and up-to-date.")
    
    if total_extra > 0:
        print(f"\n⚠️  Found {total_extra} extra transactions in existing data")
        print(f"   This is unusual - transactions should not disappear from bank records.")
        print(f"   Review these carefully before any changes.")
    
    print("\n" + "="*80)
    print("Comparison complete - No data was modified")
    print("="*80 + "\n")
    
    # Save detailed report
    if all_stats:
        report_file = 'comparison_report.csv'
        pd.DataFrame(all_stats).to_csv(report_file, index=False)
        print(f"💾 Detailed report saved to: {report_file}\n")
    
    return all_stats, accounts_with_missing

if __name__ == "__main__":
    import sys
    
    existing_dir = './data'
    fresh_dir = './data_full_test'
    
    if len(sys.argv) > 1:
        existing_dir = sys.argv[1]
    if len(sys.argv) > 2:
        fresh_dir = sys.argv[2]
    
    compare_directories(existing_dir, fresh_dir)

