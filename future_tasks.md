# Current issues:
- Leumi scraper is not working

# Fixes
- Add option to drag manually files 

# Enhachments
- Change json to yaml
- Improve security
- Add comment in csv on last succesful scrape in case there isn't any new transactions:
   - After succesful scrape add comment ( last line before the new transaction ) with the scrape data and on which starting and end date the scrape work
- Find gaps in transaction if based on the comments in the csv
- If there is transaction for card but it not in json/yaml anymore so that means he is gbselete 
g Find way to ignore bank2bank transactions 
